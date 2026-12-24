using System.Threading;
using ChannelApp.Data;
using ChannelApp.Models;
using Microsoft.EntityFrameworkCore;

namespace ChannelApp.Repositories
{
    public class StudentRepository : IStudentRepository
    {
        private readonly AppDbContext _context;

        public StudentRepository(AppDbContext context)
        {
            _context = context;
        }

        public async Task<IEnumerable<Student>> GetAllAsync(CancellationToken cancellationToken = default)
        {
            return await _context.Students
                .OrderByDescending(s => s.CreatedAtUtc)
                .ToListAsync(cancellationToken);
        }

        public async Task<Student?> GetByIdAsync(Guid id, CancellationToken cancellationToken = default)
        {
            return await _context.Students.FindAsync(new object[] { id }, cancellationToken);
        }

        public async Task<Student> AddAsync(Student student, CancellationToken cancellationToken = default)
        {
            await _context.Students.AddAsync(student, cancellationToken);
            await _context.SaveChangesAsync(cancellationToken);
            return student;
        }

        public async Task DeleteAsync(Student student, CancellationToken cancellationToken = default)
        {
            _context.Students.Remove(student);
            await _context.SaveChangesAsync(cancellationToken);
        }

        public async Task<bool> ExistsByEmailOrEnrollmentAsync(string email, string enrollmentNumber, CancellationToken cancellationToken = default)
        {
            return await _context.Students
                .AnyAsync(s => s.Email == email || s.EnrollmentNumber == enrollmentNumber, cancellationToken);
        }
    }
}