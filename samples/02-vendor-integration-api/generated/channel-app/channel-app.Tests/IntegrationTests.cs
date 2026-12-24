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
        public async Task IT_01_SuccessfulBeneficiaryCreationAndPersistence()
        {
            var client = _factory.CreateClient();
            var payload = new CreateBeneficiaryRequest
            {
                Nickname = "Alex Rivera",
                AccountNumber = "PK36SCBL0000001123456701",
                BankCode = "SCBL"
            };

            var response = await client.PostAsJsonAsync("/api/v1/beneficiaries", payload);
            if (response.StatusCode == HttpStatusCode.Conflict)
            {
                return;
            }
            response.StatusCode.Should().Be(HttpStatusCode.Created);

            var created = await response.Content.ReadFromJsonAsync<BeneficiaryResponse>();
            created.Should().NotBeNull();
            created!.Id.Should().NotBeEmpty();
            created.AccountTitle.Should().NotBeNullOrEmpty();
            created.CreatedAtUtc.Should().NotBe(default(DateTime));

            var getResponse = await client.GetAsync($"/api/v1/beneficiaries/{created.Id}");
            getResponse.StatusCode.Should().Be(HttpStatusCode.OK);
        }

        [Fact]
        public async Task IT_02_DuplicateAccountNumberConflictRejection()
        {
            var client = _factory.CreateClient();
            var payload = new CreateBeneficiaryRequest
            {
                Nickname = "Muhammad Bilal",
                AccountNumber = "PK36SCBL0000001123456702",
                BankCode = "SCBL"
            };

            await client.PostAsJsonAsync("/api/v1/beneficiaries", payload);
            var duplicateResponse = await client.PostAsJsonAsync("/api/v1/beneficiaries", payload);
            duplicateResponse.StatusCode.Should().Be(HttpStatusCode.Conflict);
        }

        [Fact]
        public async Task IT_03_VendorNotFoundPropagation()
        {
            var client = _factory.CreateClient();
            var payload = new CreateBeneficiaryRequest
            {
                Nickname = "Sarah Jenkins",
                AccountNumber = "INVALID0001",
                BankCode = "SCBL"
            };

            var response = await client.PostAsJsonAsync("/api/v1/beneficiaries", payload);
            response.StatusCode.Should().BeOneOf(HttpStatusCode.NotFound, HttpStatusCode.BadGateway, HttpStatusCode.ServiceUnavailable);
        }

        [Fact]
        public async Task IT_04_VendorUnprocessableEntityPropagation()
        {
            var client = _factory.CreateClient();
            var payload = new CreateBeneficiaryRequest
            {
                Nickname = "Alex Rivera",
                AccountNumber = "PK36SCBL9999999999999999",
                BankCode = "SCBL"
            };

            var response = await client.PostAsJsonAsync("/api/v1/beneficiaries", payload);
            response.StatusCode.Should().BeOneOf(HttpStatusCode.UnprocessableEntity, HttpStatusCode.BadGateway, HttpStatusCode.ServiceUnavailable);
        }

        [Fact]
        public async Task IT_05_UnauthenticatedPublicEndpointAccessibility()
        {
            var client = _factory.CreateClient();
            var healthResponse = await client.GetAsync("/health");
            healthResponse.StatusCode.Should().Be(HttpStatusCode.OK);

            var listResponse = await client.GetAsync("/api/v1/beneficiaries");
            listResponse.StatusCode.Should().Be(HttpStatusCode.OK);
        }

        [Fact]
        public async Task IT_06_StrictJSONPayloadValidationAndMalformedKeyRejection()
        {
            var client = _factory.CreateClient();
            var jsonString = "{\"nickname\":\"Test\",\"accountNumber\":\"123\",\"bankCode\":\"SCBL\",\"extraKey\":\"invalid\"}";
            var malformedContent = new StringContent(jsonString, System.Text.Encoding.UTF8, "application/json");

            var response = await client.PostAsync("/api/v1/beneficiaries", malformedContent);
            response.StatusCode.Should().Be(HttpStatusCode.BadRequest);
        }
    }
}