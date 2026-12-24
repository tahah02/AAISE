using System.Threading;
using ChannelApp.DTOs;
using ChannelApp.Services;
using Microsoft.AspNetCore.Mvc;

namespace ChannelApp.Controllers
{
    [ApiController]
    [Route("api/v1/students")]
    public class StudentsController : ControllerBase
    {
        private readonly IStudentService _studentService;

        public StudentsController(IStudentService studentService)
        {
            _studentService = studentService;
        }

        [HttpGet]
        public async Task<ActionResult<IEnumerable<StudentResponse>>> GetAll([FromQuery] string? search, CancellationToken cancellationToken)
        {
            var students = await _studentService.GetAllStudentsAsync(search, cancellationToken);
            return Ok(students);
        }

        [HttpGet("count")]
        public async Task<IActionResult> GetCount(CancellationToken cancellationToken)
        {
            var count = await _studentService.GetStudentCountAsync(cancellationToken);
            return Ok(new { totalStudents = count });
        }

        [HttpGet("{id:guid}")]
        public async Task<ActionResult<StudentResponse>> GetById(Guid id, CancellationToken cancellationToken)
        {
            var student = await _studentService.GetStudentByIdAsync(id, cancellationToken);
            if (student == null)
            {
                return NotFound(new ProblemDetails
                {
                    Status = StatusCodes.Status404NotFound,
                    Title = "Not Found",
                    Detail = $"Student with ID '{id}' was not found.",
                    Instance = HttpContext.Request.Path
                });
            }
            return Ok(student);
        }

        [HttpPost]
        public async Task<ActionResult<StudentResponse>> Create([FromBody] CreateStudentRequest request, CancellationToken cancellationToken)
        {
            try
            {
                var created = await _studentService.CreateStudentAsync(request, cancellationToken);
                return CreatedAtAction(nameof(GetById), new { id = created.Id }, created);
            }
            catch (DuplicateStudentException ex)
            {
                return Conflict(new ProblemDetails
                {
                    Status = StatusCodes.Status409Conflict,
                    Title = "Conflict",
                    Detail = ex.Message,
                    Instance = HttpContext.Request.Path
                });
            }
        }

        [HttpDelete("{id:guid}")]
        public async Task<IActionResult> Delete(Guid id, CancellationToken cancellationToken)
        {
            var deleted = await _studentService.DeleteStudentAsync(id, cancellationToken);
            if (!deleted)
            {
                return NotFound(new ProblemDetails
                {
                    Status = StatusCodes.Status404NotFound,
                    Title = "Not Found",
                    Detail = $"Student with ID '{id}' was not found.",
                    Instance = HttpContext.Request.Path
                });
            }
            return NoContent();
        }
    }
}