using System.Threading;
using ChannelApp.Data;
using ChannelApp.Models;
using Microsoft.EntityFrameworkCore;

namespace ChannelApp.Repositories
{
    public class BeneficiaryRepository : IBeneficiaryRepository
    { 
        private readonly AppDbContext _context;

        public BeneficiaryRepository(AppDbContext context)
        {
            _context = context;
        }

        public async Task<Beneficiary?> GetByIdAsync(Guid id, CancellationToken cancellationToken = default)
        {
            return await _context.Beneficiaries.FindAsync(new object[] { id }, cancellationToken);
        }

        public async Task<Beneficiary?> GetByAccountNumberAsync(string accountNumber, CancellationToken cancellationToken = default)
        {
            return await _context.Beneficiaries
                .FirstOrDefaultAsync(b => b.AccountNumber == accountNumber, cancellationToken);
        }

        public async Task<IEnumerable<Beneficiary>> GetAllAsync(CancellationToken cancellationToken = default)
        {
            return await _context.Beneficiaries.ToListAsync(cancellationToken);
        }

        public async Task<Beneficiary> AddAsync(Beneficiary beneficiary, CancellationToken cancellationToken = default)
        {
            await _context.Beneficiaries.AddAsync(beneficiary, cancellationToken);
            await _context.SaveChangesAsync(cancellationToken);
            return beneficiary;
        }

        public async Task<int> SaveChangesAsync(CancellationToken cancellationToken = default)
        {
            return await _context.SaveChangesAsync(cancellationToken);
        }
    }
}