using System;
using System.Threading;
using System.Threading.Tasks;
using System.Net;
using System.Net.Http;
using System.Net.Http.Json;
using System.Text.Json;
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
            json.GetProperty("status" ).GetString().Should().Be("healthy");
        }

        [Fact]
        public async Task IT_02_CreateStudentSuccess()
        {
            var client = _factory.CreateClient();
            var request = new CreateStudentRequest
            {
                FullName = "Sarah Jenkins",
                Email = $"sarah.jenkins.{Guid.NewGuid():N}@test.com",
                EnrollmentNumber = $"ENR-{Guid.NewGuid().ToString().Substring(0, 6)}"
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
        public async Task IT_03_DuplicateStudentEmailEnrollmentConflictHandling()
        {
            var client = _factory.CreateClient();
            var email = $"alex.rivera.{Guid.NewGuid():N}@test.com";
            var enr = $"ENR-ALEX-{Guid.NewGuid().ToString().Substring(0, 4)}";

            var request1 = new CreateStudentRequest
            {
                FullName = "Alex Rivera",
                Email = email,
                EnrollmentNumber = enr
            };

            var response1 = await client.PostAsJsonAsync("/api/v1/students", request1);
            response1.StatusCode.Should().Be(HttpStatusCode.Created);

            var request2 = new CreateStudentRequest
            {
                FullName = "Another Alex",
                Email = email,
                EnrollmentNumber = enr
            };

            var response2 = await client.PostAsJsonAsync("/api/v1/students", request2);
            response2.StatusCode.Should().Be(HttpStatusCode.Conflict);
        }

        [Fact]
        public async Task IT_04_CreateStudentValidationFailure()
        {
            var client = _factory.CreateClient();
            var request = new CreateStudentRequest
            {
                FullName = "",
                Email = "invalid-email-format",
                EnrollmentNumber = "AB"
            };

            var response = await client.PostAsJsonAsync("/api/v1/students", request);
            response.StatusCode.Should().Be(HttpStatusCode.BadRequest);
        }

        [Fact]
        public async Task IT_05_RetrieveStudentListAndIndividualRecord()
        {
            var client = _factory.CreateClient();
            var request = new CreateStudentRequest
            {
                FullName = "Elena Rostova",
                Email = $"elena.rostova.{Guid.NewGuid():N}@test.com",
                EnrollmentNumber = $"ENR-ELENA-{Guid.NewGuid().ToString().Substring(0, 4)}"
            };

            var createResponse = await client.PostAsJsonAsync("/api/v1/students", request);
            createResponse.StatusCode.Should().Be(HttpStatusCode.Created);
            var created = await createResponse.Content.ReadFromJsonAsync<StudentResponse>();

            var listResponse = await client.GetAsync("/api/v1/students");
            listResponse.StatusCode.Should().Be(HttpStatusCode.OK);

            var getResponse = await client.GetAsync($"/api/v1/students/{created!.Id}");
            getResponse.StatusCode.Should().Be(HttpStatusCode.OK);
            var fetched = await getResponse.Content.ReadFromJsonAsync<StudentResponse>();
            fetched!.Id.Should().Be(created.Id);

            var notFoundResponse = await client.GetAsync($"/api/v1/students/{Guid.NewGuid()}");
            notFoundResponse.StatusCode.Should().Be(HttpStatusCode.NotFound);
        }

        [Fact]
        public async Task IT_06_DeleteStudentSuccessAndNotFound()
        {
            var client = _factory.CreateClient();
            var request = new CreateStudentRequest
            {
                FullName = "Muhammad Bilal",
                Email = $"muhammad.bilal.{Guid.NewGuid():N}@test.com",
                EnrollmentNumber = $"ENR-MB-{Guid.NewGuid().ToString().Substring(0, 4)}"
            };

            var createResponse = await client.PostAsJsonAsync("/api/v1/students", request);
            createResponse.StatusCode.Should().Be(HttpStatusCode.Created);
            var created = await createResponse.Content.ReadFromJsonAsync<StudentResponse>();

            var deleteResponse = await client.DeleteAsync($"/api/v1/students/{created!.Id}");
            deleteResponse.StatusCode.Should().Be(HttpStatusCode.NoContent);

            var secondDeleteResponse = await client.DeleteAsync($"/api/v1/students/{created.Id}");
            secondDeleteResponse.StatusCode.Should().Be(HttpStatusCode.NotFound);
        }
    }
}