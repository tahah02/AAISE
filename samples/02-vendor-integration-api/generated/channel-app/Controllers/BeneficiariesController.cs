using System.Threading;
using ChannelApp.DTOs;
using ChannelApp.Services;
using Microsoft.AspNetCore.Mvc;

namespace ChannelApp.Controllers
{
    [ApiController]
    [Route("api/v1/beneficiaries")]
    public class BeneficiariesController : ControllerBase
    {
        private readonly IBeneficiaryService _service;

        public BeneficiariesController(IBeneficiaryService service)
        {
            _service = service;
        }

        [HttpGet]
        public async Task<ActionResult<IEnumerable<BeneficiaryResponse>>> GetAll(CancellationToken cancellationToken)
        {
            var result = await _service.GetAllBeneficiariesAsync(cancellationToken);
            return Ok(result);
        }

        [HttpGet("{id:guid}")]
        public async Task<ActionResult<BeneficiaryResponse>> GetById(Guid id, CancellationToken cancellationToken)
        {
            var result = await _service.GetBeneficiaryByIdAsync(id, cancellationToken);
            if (result == null)
            {
                return NotFound();
            }
            return Ok(result);
        }

        [HttpPost]
        public async Task<ActionResult<BeneficiaryResponse>> Create([FromBody] CreateBeneficiaryRequest request, CancellationToken cancellationToken)
        {
            var created = await _service.CreateBeneficiaryAsync(request, cancellationToken);
            return CreatedAtAction(nameof(GetById), new { id = created.Id }, created);
        }
    }
}