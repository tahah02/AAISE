using System.Text.Json.Serialization;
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
        public void UT_01_ValidStudentEntityCreationAndUtcTimestamp()
        {
            var student = new Student
            {
                Id = Guid.NewGuid(),
                FullName = "Sarah Jenkins",
                Email = "sarah.jenkins@test.com",
                EnrollmentNumber = "ENR-2023-001",
                CreatedAtUtc = DateTime.UtcNow
            };

            student.Id.Should().NotBe(Guid.Empty);
            student.FullName.Should().Be("Sarah Jenkins");
            student.CreatedAtUtc.Kind.Should().Be(DateTimeKind.Utc);
        }

        [Fact]
        public void UT_02_UnicodeScalarLengthValidation()
        {
            var requestLong = new CreateStudentRequest
            {
                FullName = new string('é', 121),
                Email = "sarah.jenkins@test.com",
                EnrollmentNumber = "ENR-001"
            };
            var context = new ValidationContext(requestLong);
            var results = new System.Collections.Generic.List<ValidationResult>();
            var isValid = Validator.TryValidateObject(requestLong, context, results, true);
            isValid.Should().BeFalse();
        }

        [Fact]
        public void UT_03_StrictJsonUnmappedMemberRejection()
        {
            var options = new System.Text.Json.JsonSerializerOptions
            {
                UnmappedMemberHandling = System.Text.Json.Serialization.JsonUnmappedMemberHandling.Disallow
            };
            string jsonPayload = "{\"fullName\": \"Alex Rivera\", \"email\": \"alex@test.com\", \"enrollmentNumber\": \"ENR-02\", \"unexpectedField\": \"malicious\"}";
            
            Action act = () => System.Text.Json.JsonSerializer.Deserialize<CreateStudentRequest>(jsonPayload, options);
            act.Should().Throw<System.Text.Json.JsonException>();
        }

        [Fact]
        public async Task UT_04_SqlitePragmaInterceptorEnforcement()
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
                    var journalResult = await cmd.ExecuteScalarAsync();
                    journalResult?.ToString()?.ToLower().Should().Be("wal");
                }
            }
            finally
            {
                try { File.Delete(dbPath); } catch (IOException) { }
            }
        }

        [Fact]
        public async Task UT_05_CaseInsensitiveSubstringMatchLinqTranslation()
        {
            var dbPath = Path.Combine(Path.GetTempPath(), $"search_{Guid.NewGuid():N}.db");
            try
            {
                var options = new DbContextOptionsBuilder<AppDbContext>()
                    .UseSqlite($"Data Source={dbPath};Pooling=False")
                    .Options;

                using (var ctx = new AppDbContext(options))
                {
                    ctx.Database.EnsureCreated();
                    ctx.Students.Add(new Student
                    {
                        Id = Guid.NewGuid(),
                        FullName = "Muhammad Bilal",
                        Email = "muhammad.bilal@test.com",
                        EnrollmentNumber = "ENR-MB-01",
                        CreatedAtUtc = DateTime.UtcNow
                    });
                    await ctx.SaveChangesAsync();

                    var repo = new ChannelApp.Repositories.StudentRepository(ctx);
                    var results = await repo.GetAllAsync("MUHAMMAD");
                    results.Should().ContainSingle(s => s.FullName == "Muhammad Bilal");
                }
            }
            finally
            {
                try { File.Delete(dbPath); } catch (IOException) { }
            }
        }

        [Fact]
        public async Task UT_06_ImmutableCreatedAtPersistenceCheck()
        {
            var dbPath = Path.Combine(Path.GetTempPath(), $"immutable_{Guid.NewGuid():N}.db");
            try
            {
                var options = new DbContextOptionsBuilder<AppDbContext>()
                    .UseSqlite($"Data Source={dbPath};Pooling=False")
                    .Options;

                DateTime originalTime;
                Guid studentId;
                
                using (var ctx = new AppDbContext(options))
                {
                    ctx.Database.EnsureCreated();
                    var student = new Student
                    {
                        Id = Guid.NewGuid(),
                        FullName = "Elena Rostova",
                        Email = "elena@test.com",
                        EnrollmentNumber = "ENR-ELENA-01",
                        CreatedAtUtc = new DateTime(2023, 1, 1, 0, 0, 0, DateTimeKind.Utc)
                    };
                    originalTime = student.CreatedAtUtc;
                    studentId = student.Id;
                    ctx.Students.Add(student);
                    await ctx.SaveChangesAsync();
                }

                using (var ctx = new AppDbContext(options))
                {
                    var student = await ctx.Students.FindAsync(studentId);
                    student.Should().NotBeNull();
                    student!.FullName = "Elena Updated";
                    await ctx.SaveChangesAsync();
                }

                using (var ctx = new AppDbContext(options))
                {
                    var student = await ctx.Students.FindAsync(studentId);
                    student!.CreatedAtUtc.Should().Be(originalTime);
                }
            }
            finally
            {
                try { File.Delete(dbPath); } catch (IOException) { }
            }
        }
    }
}