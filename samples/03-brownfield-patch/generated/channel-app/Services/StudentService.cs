using System.Threading;
using ChannelApp.DTOs;

namespace ChannelApp.Services
{
    public class DuplicateStudentException : Exception
    {
        public DuplicateStudentException(string message) : base(message) { }
    }
}

namespace ChannelApp.Services
{
    using ChannelApp.Models;
    using ChannelApp.Repositories;

    public class StudentService : IStudentService
    {
        private readonly IStudentRepository _studentRepository;

        public StudentService(IStudentRepository studentRepository)
        {
            _studentRepository = studentRepository;
        }

        public async Task<IEnumerable<StudentResponse>> GetAllStudentsAsync(string? search = null, CancellationToken cancellationToken = default)
        {
            var students = await _studentRepository.GetAllAsync(search, cancellationToken);
            return students.Select(MapToResponse);
        }

        public async Task<StudentResponse?> GetStudentByIdAsync(Guid id, CancellationToken cancellationToken = default)
        {
            var student = await _studentRepository.GetByIdAsync(id, cancellationToken);
            return student == null ? null : MapToResponse(student);
        }

        public async Task<StudentResponse> CreateStudentAsync(CreateStudentRequest request, CancellationToken cancellationToken = default)
        {
            var exists = await _studentRepository.ExistsByEmailOrEnrollmentAsync(request.Email, request.EnrollmentNumber, cancellationToken);
            if (exists)
            {
                throw new DuplicateStudentException($"A student with email '{request.Email}' or enrollment number '{request.EnrollmentNumber}' already exists.");
            }

            var student = new Student
            {
                Id = Guid.NewGuid(),
                FullName = request.FullName.Trim(),
                Email = request.Email.Trim().ToLowerInvariant(),
                EnrollmentNumber = request.EnrollmentNumber.Trim(),
                CreatedAtUtc = DateTime.UtcNow
            };

            await _studentRepository.AddAsync(student, cancellationToken);
            return MapToResponse(student);
        }

        public async Task<bool> DeleteStudentAsync(Guid id, CancellationToken cancellationToken = default)
        {
            var student = await _studentRepository.GetByIdAsync(id, cancellationToken);
            if (student == null)
            {
                return false;
            }

            await _studentRepository.DeleteAsync(student, cancellationToken);
            return true;
        }

        public async Task<int> GetStudentCountAsync(CancellationToken cancellationToken = default)
        {
            return await _studentRepository.GetCountAsync(cancellationToken);
        }

        private static StudentResponse MapToResponse(Student student)
        {
            return new StudentResponse
            {
                Id = student.Id,
                FullName = student.FullName,
                Email = student.Email,
                EnrollmentNumber = student.EnrollmentNumber,
                CreatedAtUtc = student.CreatedAtUtc.ToString("o")
            };
        }
    }
}