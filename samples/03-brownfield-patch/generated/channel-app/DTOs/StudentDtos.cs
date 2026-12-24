using System.ComponentModel.DataAnnotations;

namespace ChannelApp.DTOs
{
    public class CreateStudentRequest
    {
        [Required(ErrorMessage = "FullName is required")]
        [StringLength(120, MinimumLength = 2, ErrorMessage = "FullName must be between 2 and 120 characters")]
        public string FullName { get; set; } = string.Empty;

        [Required(ErrorMessage = "Email is required")]
        [EmailAddress(ErrorMessage = "Email format is invalid")]
        public string Email { get; set; } = string.Empty;

        [Required(ErrorMessage = "EnrollmentNumber is required")]
        [StringLength(30, MinimumLength = 3, ErrorMessage = "EnrollmentNumber must be between 3 and 30 characters")]
        public string EnrollmentNumber { get; set; } = string.Empty;
    }

    public class StudentResponse
    {
        public Guid Id { get; set; }
        public string FullName { get; set; } = string.Empty;
        public string Email { get; set; } = string.Empty;
        public string EnrollmentNumber { get; set; } = string.Empty;
        public string CreatedAtUtc { get; set; } = string.Empty;
    }
}