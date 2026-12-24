using System.ComponentModel.DataAnnotations;

namespace MockVendorApi.DTOs
{
    public class VerifyAccountRequest
    {
        [Required]
        public string AccountNumber { get; set; } = string.Empty;

        [Required]
        public string BankCode { get; set; } = string.Empty;
    }

    public class VerifyAccountResponse
    {
        public bool Verified { get; set; }
        public string? AccountTitle { get; set; }
        public string? BankCode { get; set; }
        public string? Status { get; set; }
        public string? Reason { get; set; }
    }
}