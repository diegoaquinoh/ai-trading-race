using AiTradingRace.Domain.Entities;
using AiTradingRace.Domain.Entities.FixedIncome;
using AiTradingRace.Infrastructure.Database.FixedIncome;
using Microsoft.EntityFrameworkCore;

namespace AiTradingRace.Infrastructure.Database;

public sealed class TradingDbContext : DbContext
{
    public TradingDbContext(DbContextOptions<TradingDbContext> options)
        : base(options)
    {
    }

    // Authentication entities
    public DbSet<User> Users => Set<User>();
    public DbSet<ApiKey> ApiKeys => Set<ApiKey>();

    // Fixed income (SQL schema "fi"; see FixedIncomeModelConfiguration)
    public DbSet<ExperimentDefinition> FiExperimentDefinitions => Set<ExperimentDefinition>();
    public DbSet<ExperimentRun> FiExperimentRuns => Set<ExperimentRun>();
    public DbSet<StrategyInstance> FiStrategyInstances => Set<StrategyInstance>();
    public DbSet<Cycle> FiCycles => Set<Cycle>();
    public DbSet<FiPortfolio> FiPortfolios => Set<FiPortfolio>();
    public DbSet<PortfolioStateVersion> FiPortfolioStateVersions => Set<PortfolioStateVersion>();
    public DbSet<PortfolioEvent> FiPortfolioEvents => Set<PortfolioEvent>();
    public DbSet<OrderIntent> FiOrderIntents => Set<OrderIntent>();
    public DbSet<Fill> FiFills => Set<Fill>();
    public DbSet<Settlement> FiSettlements => Set<Settlement>();
    public DbSet<Journal> FiJournals => Set<Journal>();
    public DbSet<JournalEntry> FiJournalEntries => Set<JournalEntry>();
    public DbSet<CashFlowEvent> FiCashFlowEvents => Set<CashFlowEvent>();
    public DbSet<ValuationSnapshot> FiValuationSnapshots => Set<ValuationSnapshot>();
    public DbSet<Decision> FiDecisions => Set<Decision>();
    public DbSet<DecisionAttempt> FiDecisionAttempts => Set<DecisionAttempt>();
    public DbSet<PolicyEvaluation> FiPolicyEvaluations => Set<PolicyEvaluation>();
    public DbSet<ToolTrace> FiToolTraces => Set<ToolTrace>();
    public DbSet<UsageRecord> FiUsageRecords => Set<UsageRecord>();
    public DbSet<CommandRecord> FiCommandRecords => Set<CommandRecord>();

    protected override void OnModelCreating(ModelBuilder modelBuilder)
    {
        base.OnModelCreating(modelBuilder);

        ConfigureUsers(modelBuilder);
        ConfigureApiKeys(modelBuilder);

        FixedIncomeModelConfiguration.Apply(modelBuilder);
    }

    private static void ConfigureUsers(ModelBuilder modelBuilder)
    {
        modelBuilder.Entity<User>(builder =>
        {
            builder.ToTable("Users");
            builder.HasKey(x => x.Id);
            
            builder.Property(x => x.Email)
                .IsRequired()
                .HasMaxLength(256);
            
            builder.HasIndex(x => x.Email).IsUnique();
            
            builder.Property(x => x.Name)
                .IsRequired()
                .HasMaxLength(100);
            
            builder.Property(x => x.Role)
                .HasConversion<int>();
            
            builder.Property(x => x.ExternalId)
                .HasMaxLength(256);
            
            builder.HasIndex(x => x.ExternalId);
            
            builder.Property(x => x.CreatedAt)
                .HasDefaultValueSql("SYSUTCDATETIME()");
            
            builder.HasMany(x => x.ApiKeys)
                .WithOne(k => k.User)
                .HasForeignKey(k => k.UserId)
                .OnDelete(DeleteBehavior.Cascade);
        });
    }

    private static void ConfigureApiKeys(ModelBuilder modelBuilder)
    {
        modelBuilder.Entity<ApiKey>(builder =>
        {
            builder.ToTable("ApiKeys");
            builder.HasKey(x => x.Id);
            
            builder.Property(x => x.KeyHash)
                .IsRequired()
                .HasMaxLength(256);
            
            builder.Property(x => x.KeyPrefix)
                .IsRequired()
                .HasMaxLength(8);
            
            builder.HasIndex(x => x.KeyPrefix);
            
            builder.Property(x => x.Name)
                .IsRequired()
                .HasMaxLength(100);
            
            builder.Property(x => x.Scopes)
                .HasMaxLength(500);
            
            builder.Property(x => x.CreatedAt)
                .HasDefaultValueSql("SYSUTCDATETIME()");
        });
    }
}
