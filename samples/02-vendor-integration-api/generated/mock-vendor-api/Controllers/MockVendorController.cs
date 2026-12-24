using Microsoft.AspNetCore.Mvc;
using MockVendorApi.DTOs;
using MockVendorApi.Services;

namespace MockVendorApi.Controllers
{
    [ApiController]
    [Route("vendor/v1/accounts")]
    public class MockVendorController : ControllerBase
    {
        private readonly IMockVendorStore _vendorStore;

        public MockVendorController(IMockVendorStore vendorStore)
        {
            _vendorStore = vendorStore;
        }

        [HttpPost("verify")]
        public IActionResult VerifyAccount([FromBody] VerifyAccountRequest request)
        {
            if (request == null || string.IsNullOrWhiteSpace(request.AccountNumber) || string.IsNullOrWhiteSpace(request.BankCode))
            {
                return BadRequest(new { verified = false, reason = "Invalid request payload" });
            }

            var result = _vendorStore.VerifyAccount(request.AccountNumber, request.BankCode);

            if (result.Verified)
            {
                return Ok(result);
            }

            if (result.Reason == "Account is inactive or restricted")
            {
                return StatusCode(422, result);
            }

            return NotFound(result);
        }
    }
}