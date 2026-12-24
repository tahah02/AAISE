using System;

namespace ChannelApp.Models
{
    public class Beneficiary
    {
        public Guid Id { get; set; } = Guid.NewGuid();
        public string Nickname { get; set; } = string.Empty;
        public string AccountNumber { get; set; } = string.Empty;
        public string BankCode { get; set; } = string.Empty;
        public string AccountTitle { get; set; } = string.Empty;
        public DateTime CreatedAtUtc { get; set; } = DateTime.UtcNow;
    }
}