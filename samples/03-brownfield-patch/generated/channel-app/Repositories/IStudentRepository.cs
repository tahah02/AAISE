using System.Threading;
using ChannelApp.Models;

namespace ChannelApp.Repositories
{
    public interface IStudentRepository
    {
        Task<IEnumerable<Student>> GetAllAsync(string? search = null, CancellationToken cancellationToken = default);
        Task<Student?> GetByIdAsync(Guid id, CancellationToken cancellationToken = default);
        Task<Student> AddAsync(Student student, CancellationToken cancellationToken = default);
        Task DeleteAsync(Student student, CancellationToken cancellationToken = default);
        Task<bool> ExistsByEmailOrEnrollmentAsync(string email, string enrollmentNumber, CancellationToken cancellationToken = default);
        Task<int> GetCountAsync(CancellationToken cancellationToken = default);
    }
}