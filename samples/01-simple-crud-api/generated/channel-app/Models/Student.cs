using System;

namespace ChannelApp.Models
{
    public class Student
    {
        public Guid Id { get; set; }
        public string FullName { get; set; } = string.Empty;
        public string Email { get; set; } = string.Empty;
        public string EnrollmentNumber { get; set; } = string.Empty;
        public DateTime CreatedAtUtc { get; set; }
    }
}