using System.Net;
using System.Net.Http.Json;
using FluentAssertions;
using Microsoft.AspNetCore.Mvc.Testing;
using Xunit;

namespace MockVendorApi.Tests
{
    public class MockApiTests : IClassFixture<WebApplicationFactory<Program>>
    {
        private readonly HttpClient _client;

        public MockApiTests(WebApplicationFactory<Program> factory)
        {
            _client = factory.CreateClient();
        }

        [Fact]
        public async Task MT01_ValidAccountVerification_Returns200Ok()
        {
            var request = new
            {
                accountNumber = "PK36SCBL0000001123456702",
                bankCode = "SCBL"
            };

            var response = await _client.PostAsJsonAsync("/vendor/v1/accounts/verify", request);
            response.StatusCode.Should().Be(HttpStatusCode.OK);

            var content = await response.Content.ReadFromJsonAsync<VerifyResponseDto>();
            content.Should().NotBeNull();
            content!.Verified.Should().BeTrue();
            content.AccountTitle.Should().Be("Bob Jones");
            content.BankCode.Should().Be("SCBL");
            content.Status.Should().Be("ACTIVE");
        }

        [Fact]
        public async Task MT02_InvalidAccount_Returns404NotFound()
        {
            var request = new
            {
                accountNumber = "INVALID9999",
                bankCode = "SCBL"
            };

            var response = await _client.PostAsJsonAsync("/vendor/v1/accounts/verify", request);
            response.StatusCode.Should().Be(HttpStatusCode.NotFound);

            var content = await response.Content.ReadFromJsonAsync<VerifyResponseDto>();
            content.Should().NotBeNull();
            content!.Verified.Should().BeFalse();
            content.Reason.Should().Be("Account not found");
        }

        [Fact]
        public async Task MT03_HealthCheck_Returns200Ok()
        {
            var response = await _client.GetAsync("/health");
            response.StatusCode.Should().Be(HttpStatusCode.OK);

            var content = await response.Content.ReadFromJsonAsync<HealthResponseDto>();
            content.Should().NotBeNull();
            content!.Status.Should().Be("healthy");
        }
    }

    public class VerifyResponseDto
    {
        public bool Verified { get; set; }
        public string? AccountTitle { get; set; }
        public string? BankCode { get; set; }
        public string? Status { get; set; }
        public string? Reason { get; set; }
    }

    public class HealthResponseDto
    {
        public string Status { get; set; } = string.Empty;
    }
}