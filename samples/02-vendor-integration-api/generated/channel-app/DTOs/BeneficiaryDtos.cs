using System;
using System.ComponentModel.DataAnnotations;

namespace ChannelApp.DTOs
{
    public class CreateBeneficiaryRequest
    {
        [Required(ErrorMessage = "Nickname is required")]
        [StringLength(80, MinimumLength = 2, ErrorMessage = "Nickname must be between 2 and 80 characters")]
        public string Nickname { get; set; } = string.Empty;

        [Required(ErrorMessage = "AccountNumber is required")]
        [StringLength(50, MinimumLength = 1, ErrorMessage = "AccountNumber length is invalid")]
        [RegularExpression("^[a-zA-Z0-9]+$", ErrorMessage = "AccountNumber must be alphanumeric")]
        public string AccountNumber { get; set; } = string.Empty;

        [Required(ErrorMessage = "BankCode is required")]
        [StringLength(20, MinimumLength = 2, ErrorMessage = "BankCode must be between 2 and 20 characters")]
        public string BankCode { get; set; } = string.Empty;
    }

    public class BeneficiaryResponse
    {
        public Guid Id { get; set; }
        public string Nickname { get; set; } = string.Empty;
        public string AccountNumber { get; set; } = string.Empty;
        public string BankCode { get; set; } = string.Empty;
        public string AccountTitle { get; set; } = string.Empty;
        public DateTime CreatedAtUtc { get; set; }
    }

    public class VendorVerificationRequest
    {
        public string AccountNumber { get; set; } = string.Empty;
        public string BankCode { get; set; } = string.Empty;
    }

    public class VendorVerificationResponse
    {
        public bool Verified { get; set; }
        public string AccountTitle { get; set; } = string.Empty;
        public string BankCode { get; set; } = string.Empty;
        public string Status { get; set; } = string.Empty;
        public string Reason { get; set; } = string.Empty;
    }
}