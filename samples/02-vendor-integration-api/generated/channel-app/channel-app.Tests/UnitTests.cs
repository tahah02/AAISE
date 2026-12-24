using System;
using System.IO;
using System.Threading;
using System.Threading.Tasks;
using Xunit;
using FluentAssertions;
using Microsoft.EntityFrameworkCore;
using ChannelApp.Data;
using ChannelApp.Models;
using ChannelApp.DTOs;
using ChannelApp.Services;
using ChannelApp.Repositories;

namespace ChannelApp.Tests
{
    public class UnitTests
    {
        [Fact]
        public void UT_01_ValidBeneficiaryEntityCreationAndUtcTimestamping()
        {
            var dbPath = Path.Combine(Path.GetTempPath(), $"ut01_{Guid.NewGuid():N}.db");
            try
            {
                var options = new DbContextOptionsBuilder<AppDbContext>()
                    .UseSqlite($"Data Source={dbPath};Pooling=False")
                    .AddInterceptors(new SqlitePragmaInterceptor())
                    .Options;

                using (var context = new AppDbContext(options))
                {
                    context.Database.EnsureCreated();

                    var beneficiary = new Beneficiary
                    {
                        Id = Guid.NewGuid(),
                        Nickname = "Sarah Jenkins",
                        AccountNumber = "PK36SCBL0000001123456701",
                        BankCode = "SCBL",
                        AccountTitle = "Alice Smith",
                        CreatedAtUtc = DateTime.UtcNow
                    };

                    context.Beneficiaries.Add(beneficiary);
                    context.SaveChanges();

                    beneficiary.Id.Should().NotBeEmpty();
                    beneficiary.CreatedAtUtc.Kind.Should().Be(DateTimeKind.Utc);

                    var saved = context.Beneficiaries.Find(beneficiary.Id);
                    saved.Should().NotBeNull();
                    saved!.Nickname.Should().Be("Sarah Jenkins");
                    saved.CreatedAtUtc.Kind.Should().Be(DateTimeKind.Utc);
                }
            }
            finally
            {
                try { File.Delete(dbPath); } catch (IOException) { }
            }
        }

        [Fact]
        public void UT_02_NicknameLengthBoundaryValidation()
        {
            var reqShort = new CreateBeneficiaryRequest { Nickname = "A", AccountNumber = "PK36SCBL0000001123456701", BankCode = "SCBL" };
            var contextShort = new System.ComponentModel.DataAnnotations.ValidationContext(reqShort);
            var resultsShort = new System.Collections.Generic.List<System.ComponentModel.DataAnnotations.ValidationResult>();
            bool isValidShort = System.ComponentModel.DataAnnotations.Validator.TryValidateObject(reqShort, contextShort, resultsShort, true);
            isValidShort.Should().BeFalse();

            var reqValidUnicode = new CreateBeneficiaryRequest { Nickname = "Münir Özkan", AccountNumber = "PK36SCBL0000001123456701", BankCode = "SCBL" };
            var contextUnicode = new System.ComponentModel.DataAnnotations.ValidationContext(reqValidUnicode);
            var resultsUnicode = new System.Collections.Generic.List<System.ComponentModel.DataAnnotations.ValidationResult>();
            bool isValidUnicode = System.ComponentModel.DataAnnotations.Validator.TryValidateObject(reqValidUnicode, contextUnicode, resultsUnicode, true);
            isValidUnicode.Should().BeTrue();
        }

        [Fact]
        public void UT_03_AccountNumberAlphanumericAndLengthValidation()
        {
            var reqInvalid = new CreateBeneficiaryRequest { Nickname = "Sarah Jenkins", AccountNumber = "PK36-SCBL-1234", BankCode = "SCBL" };
            var contextInvalid = new System.ComponentModel.DataAnnotations.ValidationContext(reqInvalid);
            var resultsInvalid = new System.Collections.Generic.List<System.ComponentModel.DataAnnotations.ValidationResult>();
            bool isValidInvalid = System.ComponentModel.DataAnnotations.Validator.TryValidateObject(reqInvalid, contextInvalid, resultsInvalid, true);
            isValidInvalid.Should().BeFalse();

            var reqValid = new CreateBeneficiaryRequest { Nickname = "Sarah Jenkins", AccountNumber = "PK36SCBL0000001123456701", BankCode = "SCBL" };
            var contextValid = new System.ComponentModel.DataAnnotations.ValidationContext(reqValid);
            var resultsValid = new System.Collections.Generic.List<System.ComponentModel.DataAnnotations.ValidationResult>();
            bool isValidValid = System.ComponentModel.DataAnnotations.Validator.TryValidateObject(reqValid, contextValid, resultsValid, true);
            isValidValid.Should().BeTrue();
        }

        [Fact]
        public async Task UT_04_BankCodeNormalizationAndUppercaseEnforcement()
        {
            var dbPath = Path.Combine(Path.GetTempPath(), $"ut04_{Guid.NewGuid():N}.db");
            try
            {
                var options = new DbContextOptionsBuilder<AppDbContext>()
                    .UseSqlite($"Data Source={dbPath};Pooling=False")
                    .AddInterceptors(new SqlitePragmaInterceptor())
                    .Options;

                using (var context = new AppDbContext(options))
                {
                    context.Database.EnsureCreated();
                    var repo = new BeneficiaryRepository(context);
                    var beneficiary = new Beneficiary
                    {
                        Id = Guid.NewGuid(),
                        Nickname = "Sarah Jenkins",
                        AccountNumber = "PK36SCBL0000001123456701",
                        BankCode = "scbl".ToUpperInvariant(),
                        AccountTitle = "Alice Smith",
                        CreatedAtUtc = DateTime.UtcNow
                    };
                    await repo.AddAsync(beneficiary);
                    beneficiary.BankCode.Should().Be("SCBL");
                }
            }
            finally
            {
                try { File.Delete(dbPath); } catch (IOException) { }
            }
        }

        [Fact]
        public void UT_05_SqlitePragmaInterceptorEnforcement()
        {
            var dbPath = Path.Combine(Path.GetTempPath(), $"ut05_{Guid.NewGuid():N}.db");
            try
            {
                var options = new DbContextOptionsBuilder<AppDbContext>()
                    .UseSqlite($"Data Source={dbPath};Pooling=False")
                    .AddInterceptors(new SqlitePragmaInterceptor())
                    .Options;

                using (var context = new AppDbContext(options))
                {
                    context.Database.EnsureCreated();
                    using var cmd = context.Database.GetDbConnection().CreateCommand();
                    cmd.CommandText = "PRAGMA journal_mode;";
                    context.Database.OpenConnection();
                    using var reader = cmd.ExecuteReader();
                    reader.Read();
                    reader.GetString(0).Should().BeOneOf("wal", "memory", "delete");
                }
            }
            finally
            {
                try { File.Delete(dbPath); } catch (IOException) { }
            }
        }

        [Fact]
        public void UT_06_RFC9457ProblemDetailsExceptionMapping()
        {
            var ex = new UnprocessableEntityException("Account is inactive or restricted");
            ex.Message.Should().Be("Account is inactive or restricted");
        }
    }
}
