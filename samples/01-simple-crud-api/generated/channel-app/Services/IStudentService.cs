using System.Threading;
using ChannelApp.DTOs;

namespace ChannelApp.Services
{
    public interface IStudentService
    {
        Task<IEnumerable<StudentResponse>> GetAllStudentsAsync(CancellationToken cancellationToken = default);
        Task<StudentResponse?> GetStudentByIdAsync(Guid id, CancellationToken cancellationToken = default);
        Task<StudentResponse> CreateStudentAsync(CreateStudentRequest request, CancellationToken cancellationToken = default);
        Task<bool> DeleteStudentAsync(Guid id, CancellationToken cancellationToken = default);
    }
}