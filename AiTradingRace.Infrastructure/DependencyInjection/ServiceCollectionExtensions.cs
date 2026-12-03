using AiTradingRace.Infrastructure.Database;
using Microsoft.EntityFrameworkCore;
using Microsoft.Extensions.Configuration;
using Microsoft.Extensions.DependencyInjection;

namespace AiTradingRace.Infrastructure.DependencyInjection;

public static class ServiceCollectionExtensions
{
    /// <summary>
    /// Adds the database context and the fixed income research platform services.
    /// </summary>
    public static IServiceCollection AddInfrastructureServices(
        this IServiceCollection services,
        IConfiguration configuration)
    {
        services.AddDbContext<TradingDbContext>(options =>
        {
            var connectionString = configuration.GetConnectionString("TradingDb");

            if (string.IsNullOrWhiteSpace(connectionString))
            {
                options.UseInMemoryDatabase("AiTradingRace");
            }
            else
            {
                options.UseSqlServer(connectionString);
            }
        });

        // Fixed income research platform (schema "fi", /api/v1)
        services.AddFixedIncomeServices(configuration);

        return services;
    }
}
