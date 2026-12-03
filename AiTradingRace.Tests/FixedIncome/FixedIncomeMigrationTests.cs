using AiTradingRace.Infrastructure.Database;
using Microsoft.EntityFrameworkCore;
using Microsoft.EntityFrameworkCore.Infrastructure;
using Microsoft.EntityFrameworkCore.Metadata;
using Microsoft.EntityFrameworkCore.Migrations;
using Microsoft.EntityFrameworkCore.Migrations.Operations;

namespace AiTradingRace.Tests.FixedIncome;

/// <summary>
/// The AddFixedIncomeSchema migration is additive (fi objects only), RemoveLegacyCryptoSchema drops
/// only the retired crypto race tables, and the snapshot matches the model.
/// </summary>
public class FixedIncomeMigrationTests
{
    private static readonly string[] LegacyCryptoTables =
    {
        "Agents", "DecisionLogs", "DetectedRegimes", "EquitySnapshots", "MarketAssets", "MarketCandles",
        "Portfolios", "Positions", "RegimeNodes", "RuleEdges", "RuleNodes", "Trades",
    };

    private static TradingDbContext SqlServerContext() =>
        new(new DbContextOptionsBuilder<TradingDbContext>()
            .UseSqlServer("Server=localhost;Database=design-only;User Id=x;Password=y;TrustServerCertificate=True")
            .Options);

    private static Migration CreateMigration(string name)
    {
        var migrationType = typeof(TradingDbContext).Assembly.GetTypes()
            .Single(t => typeof(Migration).IsAssignableFrom(t) && t.Name == name);
        return (Migration)Activator.CreateInstance(migrationType)!;
    }

    [Fact]
    public void AddFixedIncomeSchema_TouchesOnlyTheFiSchema()
    {
        var migration = CreateMigration("AddFixedIncomeSchema");

        Assert.NotEmpty(migration.UpOperations);
        Assert.All(migration.UpOperations, op =>
        {
            var schema = op switch
            {
                EnsureSchemaOperation e => e.Name,
                CreateTableOperation t => t.Schema,
                CreateIndexOperation i => i.Schema,
                _ => "unexpected:" + op.GetType().Name,
            };
            Assert.Equal("fi", schema);
        });
        Assert.All(migration.DownOperations, op => Assert.Equal("fi", Assert.IsType<DropTableOperation>(op).Schema));
        Assert.Equal(20, migration.UpOperations.OfType<CreateTableOperation>().Count());
    }

    [Fact]
    public void RemoveLegacyCryptoSchema_DropsOnlyTheLegacyCryptoTables()
    {
        var migration = CreateMigration("RemoveLegacyCryptoSchema");
        var expected = LegacyCryptoTables.Order().ToList();

        var dropped = migration.UpOperations.Select(op => Assert.IsType<DropTableOperation>(op)).ToList();
        Assert.All(dropped, op => Assert.Null(op.Schema));
        Assert.Equal(expected, dropped.Select(op => op.Name).Order().ToList());

        // Down recreates the same tables (plus their seed rows and indexes) and nothing else.
        Assert.All(migration.DownOperations, op => Assert.Contains(op switch
        {
            CreateTableOperation t when t.Schema is null => t.Name,
            CreateIndexOperation i when i.Schema is null => i.Table,
            InsertDataOperation d when d.Schema is null => d.Table,
            _ => "unexpected:" + op.GetType().Name,
        }, LegacyCryptoTables));
        Assert.Equal(expected, migration.DownOperations.OfType<CreateTableOperation>().Select(op => op.Name).Order().ToList());
    }

    [Fact]
    public void ModelSnapshot_MatchesCurrentModel()
    {
        using var db = SqlServerContext();
        var snapshotType = typeof(TradingDbContext).Assembly.GetTypes().Single(t => typeof(ModelSnapshot).IsAssignableFrom(t));
        var snapshot = (ModelSnapshot)Activator.CreateInstance(snapshotType, nonPublic: true)!;
        IModel snapshotModel = snapshot.Model;
        if (snapshotModel is IMutableModel mutable)
        {
            snapshotModel = mutable.FinalizeModel();
        }

        snapshotModel = db.GetService<IModelRuntimeInitializer>().Initialize(snapshotModel, designTime: true, validationLogger: null);
        var current = db.GetService<IDesignTimeModel>().Model;

        var differences = db.GetService<IMigrationsModelDiffer>()
            .GetDifferences(snapshotModel.GetRelationalModel(), current.GetRelationalModel());

        Assert.Empty(differences);
    }
}
