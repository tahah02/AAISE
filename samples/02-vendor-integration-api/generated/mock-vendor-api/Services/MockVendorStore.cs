using MockVendorApi.DTOs;

namespace MockVendorApi.Services
{
    public interface IMockVendorStore
    {
        VerifyAccountResponse VerifyAccount(string accountNumber, string bankCode);
    }

    public class MockVendorStore : IMockVendorStore
    {
        private static readonly Dictionary<string, (string Title, string Bank)> _records = new(StringComparer.OrdinalIgnoreCase)
        {
            ["PK36SCBL0000001123456701"] = ("Alice Smith", "SCBL"),
            ["PK36SCBL0000001123456702"] = ("Bob Jones", "SCBL"),
            ["PK12HBL0000002234567801"] = ("Acme Corp Ltd", "HBL"),
            ["PK99MEZN0000003345679001"] = ("Global Logistics Inc", "MEZN")
        };

        public VerifyAccountResponse VerifyAccount(string accountNumber, string bankCode)
        {
            if (string.IsNullOrWhiteSpace(accountNumber) || accountNumber.StartsWith("INVALID", StringComparison.OrdinalIgnoreCase) || accountNumber.Length < 8)
            {
                return new VerifyAccountResponse
                {
                    Verified = false,
                    Reason = "Account not found"
                };
            }

            if (accountNumber.Equals("PK36SCBL9999999999999999", StringComparison.OrdinalIgnoreCase))
            {
                return new VerifyAccountResponse
                {
                    Verified = false,
                    Reason = "Account is inactive or restricted"
                };
            }

            if (_records.TryGetValue(accountNumber, out var record))
            {
                return new VerifyAccountResponse
                {
                    Verified = true,
                    AccountTitle = record.Title,
                    BankCode = record.Bank,
                    Status = "ACTIVE"
                };
            }

            return new VerifyAccountResponse
            {
                Verified = false,
                Reason = "Account not found"
            };
        }
    }
}