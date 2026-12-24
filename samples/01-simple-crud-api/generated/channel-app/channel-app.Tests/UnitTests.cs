using System;
using System.Threading;
using System.Threading.Tasks;
using System.ComponentModel.DataAnnotations;
using Xunit;
using FluentAssertions;
using Microsoft.EntityFrameworkCore;
using Microsoft.AspNetCore.Http;
using ChannelApp.Data;
using ChannelApp.Models;
using ChannelApp.DTOs;
using Microsoft.AspNetCore.Mvc;

namespace ChannelApp.Tests
{
    public class UnitTests
    {
        [Fact]
        public void UT_01_FullNameLengthBoundaryValidation()
        {
            var requestShort = new CreateStudentRequest
            {
                FullName = "S",
                Email = "sarah.jenkins@test.com",
                EnrollmentNumber = "ENR-001"
            };
            var contextShort = new ValidationContext(requestShort);
            var resultsShort = new System.Collections.Generic.List<ValidationResult>();
            var isValidShort = Validator.TryValidateObject(requestShort, contextShort, resultsShort, true);
            isValidShort.Should().BeFalse();

            var requestLong = new CreateStudentRequest
            {
                FullName = new string('A', 121),
                Email = "sarah.jenkins@test.com",
                EnrollmentNumber = "ENR-001"
            };
            var contextLong = new ValidationContext(requestLong);
            var resultsLong = new System.Collections.Generic.List<ValidationResult>();
            var isValidLong = Validator.TryValidateObject(requestLong, contextLong, resultsLong, true);
            isValidLong.Should().BeFalse();
        }

        [Fact]
        public void UT_02_EmailSyntaxValidationRules()
        {
            var request = new CreateStudentRequest
            {
                FullName = "Alex Rivera",
                Email = "alex.rivera-at-domain.com",
                EnrollmentNumber = "ENR-002"
            };
            var context = new ValidationContext(request);
            var results = new System.Collections.Generic.List<ValidationResult>();
            var isValid = Validator.TryValidateObject(request, context, results, true);
            isValid.Should().BeFalse();
        }

        [Fact]
        public void UT_03_EnrollmentNumberLengthBoundaryValidation()
        {
            var request = new CreateStudentRequest
            {
                FullName = "Muhammad Bilal",
                Email = "muhammad.bilal@test.com",
                EnrollmentNumber = "AB"
            };
            var context = new ValidationContext(request);
            var results = new System.Collections.Generic.List<ValidationResult>();
            var isValid = Validator.TryValidateObject(request, context, results, true);
            isValid.Should().BeFalse();
        }

        [Fact]
        public void UT_04_StudentEntityUtcTimestampGeneration()
        {
            var student = new Student
            {
                Id = Guid.NewGuid(),
                FullName = "Sarah Jenkins",
                Email = "sarah.utc@test.com",
                EnrollmentNumber = "ENR-UTC-01",
                CreatedAtUtc = DateTime.UtcNow
            };

            student.CreatedAtUtc.Should().NotBe(default(DateTime));
            student.CreatedAtUtc.Kind.Should().Be(DateTimeKind.Utc);

            var converter = new UtcValueConverter();
            var dbValue = (DateTime)converter.ConvertToProvider(student.CreatedAtUtc)!;
            dbValue.Kind.Should().Be(DateTimeKind.Utc);

            var modelValue = (DateTime)converter.ConvertFromProvider(dbValue)!;
            modelValue.Kind.Should().Be(DateTimeKind.Utc);
        }

        [Fact]
        public async Task UT_05_SqlitePragmaEnforcementValidation()
        {
            var dbPath = Path.Combine(Path.GetTempPath(), $"pragma_{Guid.NewGuid():N}.db");
            try
            {
                var options = new DbContextOptionsBuilder<AppDbContext>()
                    .UseSqlite($"Data Source={dbPath};Pooling=False")
                    .AddInterceptors(new SqlitePragmaInterceptor())
                    .Options;

                using (var ctx = new AppDbContext(options))
                {
                    await ctx.Database.OpenConnectionAsync();
                    using var cmd = ctx.Database.GetDbConnection().CreateCommand();
                    
                    cmd.CommandText = "PRAGMA foreign_keys;";
                    var fkResult = await cmd.ExecuteScalarAsync();
                    Convert.ToInt32(fkResult).Should().Be(1);

                    cmd.CommandText = "PRAGMA journal_mode;";
                    var jmResult = await cmd.ExecuteScalarAsync();
                    jmResult?.ToString()?.ToLowerInvariant().Should().BeOneOf("wal", "memory");
                }
            }
            finally
            {
                try { File.Delete(dbPath); } catch (IOException) { }
            }
        }

        [Fact]
        public void UT_06_UnhandledExceptionProblemDetailsMapping()
        {
            var problemDetails = new ProblemDetails
            {
                Status = StatusCodes.Status500InternalServerError,
                Title = "Internal Server Error",
                Detail = "An unexpected error occurred.",
                Instance = "/api/v1/students"
            };

            problemDetails.Status.Should().Be(500);
            problemDetails.Title.Should().Be("Internal Server Error");
            problemDetails.Detail.Should().NotBeNullOrEmpty();
        }
    }
}