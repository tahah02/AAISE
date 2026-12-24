using System.Threading;
using ChannelApp.DTOs;
using ChannelApp.Models;
using ChannelApp.Repositories;

namespace ChannelApp.Services
{
    public class BeneficiaryService : IBeneficiaryService
    {
        private readonly IBeneficiaryRepository _repository;
        private readonly IVendorApiClient _vendorClient;

        public BeneficiaryService(IBeneficiaryRepository repository, IVendorApiClient vendorClient)
        {
            _repository = repository;
            _vendorClient = vendorClient;
        }

        public async Task<BeneficiaryResponse> CreateBeneficiaryAsync(CreateBeneficiaryRequest request, CancellationToken cancellationToken = default)
        {
            request.Nickname = request.Nickname?.Trim() ?? string.Empty;
            request.AccountNumber = request.AccountNumber?.Trim() ?? string.Empty;
            request.BankCode = request.BankCode?.Trim().ToUpperInvariant() ?? string.Empty;

            var existing = await _repository.GetByAccountNumberAsync(request.AccountNumber, cancellationToken);
            if (existing != null)
            {
                throw new InvalidOperationException($"Account number '{request.AccountNumber}' already exists.");
            }

            var vendorResponse = await _vendorClient.VerifyAccountAsync(request.AccountNumber, request.BankCode, cancellationToken);

            if (!vendorResponse.Verified)
            {
                throw new UnprocessableEntityException(vendorResponse.Reason);
            }

            var beneficiary = new Beneficiary
            {
                Id = Guid.NewGuid(),
                Nickname = request.Nickname,
                AccountNumber = request.AccountNumber,
                BankCode = request.BankCode,
                AccountTitle = vendorResponse.AccountTitle,
                CreatedAtUtc = DateTime.UtcNow
            };

            await _repository.AddAsync(beneficiary, cancellationToken);

            return MapToResponse(beneficiary);
        }

        public async Task<IEnumerable<BeneficiaryResponse>> GetAllBeneficiariesAsync(CancellationToken cancellationToken = default)
        {
            var list = await _repository.GetAllAsync(cancellationToken);
            return list.Select(MapToResponse);
        }

        public async Task<BeneficiaryResponse?> GetBeneficiaryByIdAsync(Guid id, CancellationToken cancellationToken = default)
        {
            var entity = await _repository.GetByIdAsync(id, cancellationToken);
            return entity == null ? null : MapToResponse(entity);
        }

        private static BeneficiaryResponse MapToResponse(Beneficiary b)
        {
            return new BeneficiaryResponse
            {
                Id = b.Id,
                Nickname = b.Nickname,
                AccountNumber = b.AccountNumber,
                BankCode = b.BankCode,
                AccountTitle = b.AccountTitle,
                CreatedAtUtc = b.CreatedAtUtc
            };
        }
    }

    public class UnprocessableEntityException : Exception
    {
        public UnprocessableEntityException(string message) : base(message) { }
    }
}