using System;
using System.Threading;
using System.Threading.Tasks;
using System.Net;
using System.Net.Http;
using System.Net.Http.Json;
using System.Text.Json;
using Microsoft.AspNetCore.Mvc;
using Xunit;
using FluentAssertions;
using Microsoft.AspNetCore.Mvc.Testing;
using ChannelApp;
using ChannelApp.Models;
using ChannelApp.DTOs;

namespace ChannelApp.Tests
{
    public class IntegrationTests : IClassFixture<WebApplicationFactory<Program>>
    {
        private readonly WebApplicationFactory<Program> _factory;

        public IntegrationTests(WebApplicationFactory<Program> factory)
        {
            _factory = factory;
        }

        [Fact]
        public async Task IT_01_HealthCheckEndpointSuccess()
        {
            var client = _factory.CreateClient();
            var response = await client.GetAsync("/health");

            response.StatusCode.Should().Be(HttpStatusCode.OK);
            var json = await response.Content.ReadFromJsonAsync<JsonElement>();
            json.GetProperty("status").GetString().Should().Be("healthy");
        }

        [Fact]
        public async Task IT_02_CreateStudentSuccess()
        {
            var client = _factory.CreateClient();
            var request = new CreateStudentRequest
            {
                FullName = "Alex Rivera",
                Email = $"alex.rivera.{Guid.NewGuid():N}@test.com",
                EnrollmentNumber = $"ENR-2023-002"
            };

            var response = await client.PostAsJsonAsync("/api/v1/students", request);
            response.StatusCode.Should().Be(HttpStatusCode.Created);
            response.Headers.Location.Should().NotBeNull();

            var studentResponse = await response.Content.ReadFromJsonAsync<StudentResponse>();
            studentResponse.Should().NotBeNull();
            studentResponse!.Id.Should().NotBe(Guid.Empty);
            studentResponse.FullName.Should().Be(request.FullName);
            studentResponse.Email.Should().Be(request.Email);
            studentResponse.EnrollmentNumber.Should().Be(request.EnrollmentNumber);
            studentResponse.CreatedAtUtc.Should().NotBeNullOrEmpty();
        }

        [Fact]
        public async Task IT_03_EnhancedSearchFilterWithSubstringMatching()
        {
            var client = _factory.CreateClient();
            var uniqueEmail = $"sarah.jenkins.{Guid.NewGuid():N}@test.com";
            var request = new CreateStudentRequest
            {
                FullName = "Sarah Jenkins",
                Email = uniqueEmail,
                EnrollmentNumber = $"ENR-{Guid.NewGuid().ToString()[..6]}"
            };
            var createResp = await client.PostAsJsonAsync("/api/v1/students", request);
            createResp.StatusCode.Should().Be(HttpStatusCode.Created);

            var searchResponse = await client.GetAsync("/api/v1/students?search=jenkins");
            searchResponse.StatusCode.Should().Be(HttpStatusCode.OK);
            var students = await searchResponse.Content.ReadFromJsonAsync<StudentResponse[]>();
            students.Should().NotBeNull();
            students.Should().Contain(s => s.FullName == "Sarah Jenkins");
        }

        [Fact]
        public async Task IT_04_StudentCountSummaryEndpoint()
        {
            var client = _factory.CreateClient();
            var response = await client.GetAsync("/api/v1/students/count");
            response.StatusCode.Should().Be(HttpStatusCode.OK);
            var json = await response.Content.ReadFromJsonAsync<JsonElement>();
            json.TryGetProperty("totalStudents", out var countProp).Should().BeTrue();
            countProp.GetInt32().Should().BeGreaterThanOrEqualTo(0);
        }

        [Fact]
        public async Task IT_05_PublicUnauthenticatedAccessVerification()
        {
            var client = _factory.CreateClient();
            var healthResponse = await client.GetAsync("/health");
            healthResponse.StatusCode.Should().Be(HttpStatusCode.OK);

            var studentsResponse = await client.GetAsync("/api/v1/students");
            studentsResponse.StatusCode.Should().Be(HttpStatusCode.OK);
        }

        [Fact]
        public async Task IT_06_Rfc9457ProblemDetailsErrorContract()
        {
            var client = _factory.CreateClient();
            var response = await client.GetAsync($"/api/v1/students/{Guid.NewGuid()}");
            response.StatusCode.Should().Be(HttpStatusCode.NotFound);
            response.Content.Headers.ContentType?.MediaType.Should().Be("application/problem+json");

            var problem = await response.Content.ReadFromJsonAsync<ProblemDetails>();
            problem.Should().NotBeNull();
            problem!.Status.Should().Be(404);
            problem.Title.Should().Be("Not Found");
        }
    }
}