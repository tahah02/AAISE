using ChannelApp.Data;
using ChannelApp.Repositories;
using ChannelApp.Services;
using Microsoft.AspNetCore.HttpOverrides;
using Microsoft.AspNetCore.Mvc;
using Microsoft.EntityFrameworkCore;
using System.Net.Sockets;

var builder = WebApplication.CreateBuilder(args);

builder.Services.Configure<ForwardedHeadersOptions>(options =>
{
    options.ForwardedHeaders = ForwardedHeaders.XForwardedFor | ForwardedHeaders.XForwardedProto;
});

builder.Services.AddControllers(options =>
{
    options.SuppressAsyncSuffixInActionNames = false;
}).AddJsonOptions(options =>
{
    options.JsonSerializerOptions.PropertyNameCaseInsensitive = true;
});

builder.Services.AddEndpointsApiExplorer();
builder.Services.AddSwaggerGen(c =>
{
    c.ResolveConflictingActions(apiDescriptions => apiDescriptions.First());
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

builder.Services.AddScoped<IStudentRepository, StudentRepository>();
builder.Services.AddScoped<IStudentService, StudentService>();

builder.Services.AddHealthChecks().AddDbContextCheck<AppDbContext>();
builder.Services.AddProblemDetails();

var app = builder.Build();

app.UseForwardedHeaders();

app.UseExceptionHandler(exceptionHandlerApp =>
{
    exceptionHandlerApp.Run(async context =>
    {
        context.Response.ContentType = "application/problem+json";
        var exceptionFeature = context.Features.Get<Microsoft.AspNetCore.Diagnostics.IExceptionHandlerFeature>();
        var exception = exceptionFeature?.Error;

        var statusCode = exception switch
        {
            KeyNotFoundException => StatusCodes.Status404NotFound,
            DuplicateStudentException => StatusCodes.Status409Conflict,
            TimeoutException or TaskCanceledException => StatusCodes.Status504GatewayTimeout,
            HttpRequestException or SocketException => StatusCodes.Status502BadGateway,
            OverflowException => StatusCodes.Status422UnprocessableEntity,
            Microsoft.Data.Sqlite.SqliteException => StatusCodes.Status503ServiceUnavailable,
            ArgumentException => StatusCodes.Status400BadRequest,
            _ => StatusCodes.Status500InternalServerError
        };

        context.Response.StatusCode = statusCode;
        var problemDetails = new ProblemDetails
        {
            Status = statusCode,
            Title = statusCode switch
            {
                StatusCodes.Status404NotFound => "Not Found",
                StatusCodes.Status409Conflict => "Conflict",
                StatusCodes.Status504GatewayTimeout => "Gateway Timeout",
                StatusCodes.Status502BadGateway => "Bad Gateway",
                StatusCodes.Status422UnprocessableEntity => "Unprocessable Entity",
                StatusCodes.Status503ServiceUnavailable => "Service Unavailable",
                StatusCodes.Status400BadRequest => "Bad Request",
                _ => "Internal Server Error"
            },
            Detail = exception?.Message ?? "An unexpected error occurred.",
            Instance = context.Request.Path
        };

        await context.Response.WriteAsJsonAsync(problemDetails);
    });
});

app.UseSwagger();
app.UseSwaggerUI();

app.MapControllers();
app.MapHealthChecks("/health");

using (var scope = app.Services.CreateScope())
{
    var db = scope.ServiceProvider.GetRequiredService<AppDbContext>();
    db.Database.EnsureCreated();
    DbInitializer.Initialize(db);
}

app.Run();

public partial class Program { }
