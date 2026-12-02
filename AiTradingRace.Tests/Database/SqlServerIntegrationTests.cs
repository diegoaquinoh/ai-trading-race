using AiTradingRace.Infrastructure.Database;
using Microsoft.Data.SqlClient;
using Microsoft.EntityFrameworkCore;
using Microsoft.EntityFrameworkCore.Infrastructure;
using Microsoft.EntityFrameworkCore.Migrations;
using Testcontainers.MsSql;

namespace AiTradingRace.Tests.Database;

/// <summary>
/// Integration tests that run against a real SQL Server instance in Docker.
/// These tests verify that migrations apply correctly and the schema matches entity definitions.
/// </summary>
/// <remarks>
/// These tests require Docker to be running. They use Testcontainers to spin up
/// an ephemeral SQL Server container for each test class run.
/// </remarks>
[Trait("Category", "Integration")]
public class SqlServerIntegrationTests : IAsyncLifetime
{
    private const string LastMigrationBeforeLegacyRemoval = "20261108123739_AddFixedIncomeRunCheckpoints";

    private readonly MsSqlContainer _sqlContainer;
    private TradingDbContext _dbContext = null!;

    public SqlServerIntegrationTests()
    {
        _sqlContainer = new MsSqlBuilder()
            .WithImage("mcr.microsoft.com/mssql/server:2022-latest")
            .Build();
    }

    public async Task InitializeAsync()
    {
        await _sqlContainer.StartAsync();

        // A dedicated database (the container's default connection string targets master).
        var connectionString = new SqlConnectionStringBuilder(_sqlContainer.GetConnectionString())
        {
            InitialCatalog = "AiTradingRace",
        }.ConnectionString;

        var options = new DbContextOptionsBuilder<TradingDbContext>()
            .UseSqlServer(connectionString)
            .Options;

        _dbContext = new TradingDbContext(options);

        // Apply migrations - this is the key test!
        await _dbContext.Database.MigrateAsync();
    }

    public async Task DisposeAsync()
    {
        await _dbContext.DisposeAsync();
        await _sqlContainer.DisposeAsync();
    }

    [Fact]
    public void Migrations_ApplySuccessfully()
    {
        // If we get here, InitializeAsync succeeded which means migrations applied
        Assert.True(true);
    }

    [Fact]
    public async Task Migrations_LeaveExactlyTheModelTables()
    {
        // No legacy crypto table survives, and every table of the model exists.
        Assert.Equal(ModelTables(), await DatabaseTablesAsync());
    }

    [Fact]
    public async Task RemoveLegacyCryptoSchema_RollsBackAndReapplies()
    {
        var migrator = _dbContext.GetService<IMigrator>();

        await migrator.MigrateAsync(LastMigrationBeforeLegacyRemoval);
        var rolledBack = await DatabaseTablesAsync();
        Assert.Contains("dbo.Agents", rolledBack);
        Assert.Contains("dbo.Trades", rolledBack);
        Assert.Equal(1, await CountAsync("SELECT COUNT(*) AS [Value] FROM dbo.MarketAssets WHERE Symbol = 'BTC'"));

        await _dbContext.Database.MigrateAsync();
        Assert.Equal(ModelTables(), await DatabaseTablesAsync());
    }

    private List<string> ModelTables() =>
        _dbContext.Model.GetEntityTypes()
            .Select(e => $"{e.GetSchema() ?? "dbo"}.{e.GetTableName()}")
            .Append("dbo.__EFMigrationsHistory")
            .Distinct()
            .Order()
            .ToList();

    private async Task<List<string>> DatabaseTablesAsync() =>
        (await _dbContext.Database
            .SqlQueryRaw<string>(
                "SELECT TABLE_SCHEMA + '.' + TABLE_NAME AS [Value] FROM INFORMATION_SCHEMA.TABLES WHERE TABLE_TYPE = 'BASE TABLE'")
            .ToListAsync())
        .Order()
        .ToList();

    private Task<int> CountAsync(string sql) =>
        _dbContext.Database.SqlQueryRaw<int>(sql).SingleAsync();
}
