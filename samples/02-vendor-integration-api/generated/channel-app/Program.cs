using System.Text.Json.Serialization;
using ChannelApp.Data;
using ChannelApp.Repositories;
using ChannelApp.Services;
using Microsoft.AspNetCore.Diagnostics;
using Microsoft.AspNetCore.HttpOverrides;
using Microsoft.EntityFrameworkCore;
using Microsoft.OpenApi.Models;
using System.Net.Sockets;
using Microsoft.AspNetCore.Mvc;
using System.Text.Json;

var builder = WebApplication.CreateBuilder(args);

builder.Services.Configure<ForwardedHeadersOptions>(options =>
{
    options.ForwardedHeaders = ForwardedHeaders.XForwardedFor | ForwardedHeaders.XForwardedProto;
});

var connectionString = builder.Configuration.GetConnectionString("DefaultConnection") ?? "Data Source=app.db";
var dbDir = new DirectoryInfo(AppDomain.CurrentDomain.BaseDirectory);
while (dbDir != null && !File.Exists(Path.Combine(dbDir.FullName, "channel-app.csproj")))
{
    dbDir = dbDir.Parent;
}
if (dbDir != null)
{
    connectionString = $"Data Source={Path.Combine(dbDir.FullName, "app.db")}";
}

builder.Services.AddDbContext<AppDbContext>(options =>
    options.UseSqlite(connectionString).AddInterceptors(new SqlitePragmaInterceptor()));

builder.Services.AddScoped<IBeneficiaryRepository, BeneficiaryRepository>();
builder.Services.AddScoped<IBeneficiaryService, BeneficiaryService>();

var mockVendorBaseUrl = builder.Configuration["MockVendor:BaseUrl"] ?? Environment.GetEnvironmentVariable("MOCK_VENDOR_URL") ?? "http://localhost:5100";
var timeoutSeconds = int.TryParse(builder.Configuration["MockVendor:TimeoutSeconds"], out var tSec) ? tSec : 10;

builder.Services.AddHttpClient<IVendorApiClient, VendorApiClient>(client =>
{
    client.BaseAddress = new Uri(mockVendorBaseUrl);
    client.Timeout = TimeSpan.FromSeconds(timeoutSeconds);
});

builder.Services.AddControllers(options =>
{
    options.SuppressAsyncSuffixInActionNames = false;
}).AddJsonOptions(options =>
{
    options.JsonSerializerOptions.PropertyNameCaseInsensitive = true;
    options.JsonSerializerOptions.NumberHandling = System.Text.Json.Serialization.JsonNumberHandling.Strict;
    options.JsonSerializerOptions.UnmappedMemberHandling = System.Text.Json.Serialization.JsonUnmappedMemberHandling.Disallow;
});

builder.Services.AddEndpointsApiExplorer();
builder.Services.AddSwaggerGen(c =>
{
    c.ResolveConflictingActions(apiDescriptions => apiDescriptions.First());
});

builder.Services.AddHealthChecks()
    .AddDbContextCheck<AppDbContext>();

builder.Services.AddProblemDetails();

var app = builder.Build();

app.UseForwardedHeaders();

app.UseExceptionHandler(exceptionHandlerApp =>
{
    exceptionHandlerApp.Run(async context =>
    {
        var exceptionFeature = context.Features.Get<IExceptionHandlerFeature>();
        var exception = exceptionFeature?.Error;

        var statusCode = exception switch
        {
            KeyNotFoundException => StatusCodes.Status404NotFound,
            InvalidOperationException ex when ex.Message.Contains("already exists") => StatusCodes.Status409Conflict,
            UnprocessableEntityException => StatusCodes.Status422UnprocessableEntity,
            VendorApiException vae when vae.StatusCode == System.Net.HttpStatusCode.NotFound => StatusCodes.Status404NotFound,
            VendorApiException vae when vae.StatusCode == System.Net.HttpStatusCode.UnprocessableEntity => StatusCodes.Status422UnprocessableEntity,
            TimeoutException or TaskCanceledException => StatusCodes.Status504GatewayTimeout,
            HttpRequestException or SocketException => StatusCodes.Status502BadGateway,
            OverflowException => StatusCodes.Status422UnprocessableEntity,
            JsonException => StatusCodes.Status400BadRequest,
            _ => StatusCodes.Status500InternalServerError
        };

        context.Response.StatusCode = statusCode;
        context.Response.ContentType = "application/problem+json";

        var problemDetails = new ProblemDetails
        {
            Status = statusCode,
            Title = statusCode switch
            {
                StatusCodes.Status400BadRequest => "Bad Request",
                StatusCodes.Status404NotFound => "Not Found",
                StatusCodes.Status409Conflict => "Conflict",
                StatusCodes.Status422UnprocessableEntity => "Unprocessable Entity",
                StatusCodes.Status504GatewayTimeout => "Gateway Timeout",
                StatusCodes.Status502BadGateway => "Bad Gateway",
                _ => "Internal Server Error"
            },
            Detail = exception?.Message,
            Instance = context.Request.Path
        };

        await context.Response.WriteAsJsonAsync(problemDetails);
    });
});

if (app.Environment.IsDevelopment())
{
    app.UseSwagger();
    app.UseSwaggerUI();
}

app.MapHealthChecks("/health");
app.MapControllers();

using (var scope = app.Services.CreateScope())
{
    var db = scope.ServiceProvider.GetRequiredService<AppDbContext>();
    db.Database.EnsureCreated();
    DbInitializer.Initialize(db);
}

app.Run();

public partial class Program { }
