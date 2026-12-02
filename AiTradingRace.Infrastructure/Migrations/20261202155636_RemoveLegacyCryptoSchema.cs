using System;
using Microsoft.EntityFrameworkCore.Migrations;

#nullable disable

#pragma warning disable CA1814 // Prefer jagged arrays over multidimensional

namespace AiTradingRace.Infrastructure.Migrations
{
    /// <summary>
    /// Drops the tables of the retired crypto AI Trading Race (agents, market data, portfolios,
    /// trades, equity snapshots, decision logs and the rule/regime graph). Users, ApiKeys and the
    /// fi schema are untouched. Down recreates the tables with their original seed rows only;
    /// dropped data is not restored.
    /// </summary>
    public partial class RemoveLegacyCryptoSchema : Migration
    {
        /// <inheritdoc />
        protected override void Up(MigrationBuilder migrationBuilder)
        {
            migrationBuilder.DropTable(
                name: "DetectedRegimes");

            migrationBuilder.DropTable(
                name: "EquitySnapshots");

            migrationBuilder.DropTable(
                name: "MarketCandles");

            migrationBuilder.DropTable(
                name: "Positions");

            migrationBuilder.DropTable(
                name: "RegimeNodes");

            migrationBuilder.DropTable(
                name: "RuleEdges");

            migrationBuilder.DropTable(
                name: "RuleNodes");

            migrationBuilder.DropTable(
                name: "Trades");

            migrationBuilder.DropTable(
                name: "DecisionLogs");

            migrationBuilder.DropTable(
                name: "MarketAssets");

            migrationBuilder.DropTable(
                name: "Portfolios");

            migrationBuilder.DropTable(
                name: "Agents");
        }

        /// <inheritdoc />
        protected override void Down(MigrationBuilder migrationBuilder)
        {
            migrationBuilder.CreateTable(
                name: "Agents",
                columns: table => new
                {
                    Id = table.Column<Guid>(type: "uniqueidentifier", nullable: false, defaultValueSql: "NEWID()"),
                    CreatedAt = table.Column<DateTimeOffset>(type: "datetimeoffset", nullable: false, defaultValueSql: "SYSUTCDATETIME()"),
                    DeploymentKey = table.Column<string>(type: "nvarchar(64)", maxLength: 64, nullable: true),
                    Instructions = table.Column<string>(type: "nvarchar(4000)", maxLength: 4000, nullable: false),
                    IsActive = table.Column<bool>(type: "bit", nullable: false, defaultValue: true),
                    ModelProvider = table.Column<string>(type: "nvarchar(32)", maxLength: 32, nullable: false),
                    Name = table.Column<string>(type: "nvarchar(128)", maxLength: 128, nullable: false),
                    Strategy = table.Column<string>(type: "nvarchar(512)", maxLength: 512, nullable: false)
                },
                constraints: table =>
                {
                    table.PrimaryKey("PK_Agents", x => x.Id);
                });

            migrationBuilder.CreateTable(
                name: "DetectedRegimes",
                columns: table => new
                {
                    Id = table.Column<int>(type: "int", nullable: false)
                        .Annotation("SqlServer:Identity", "1, 1"),
                    Asset = table.Column<string>(type: "nvarchar(20)", maxLength: 20, nullable: false),
                    CreatedAt = table.Column<DateTime>(type: "datetime2", nullable: false, defaultValueSql: "SYSUTCDATETIME()"),
                    DetectedAt = table.Column<DateTime>(type: "datetime2", nullable: false),
                    EndedAt = table.Column<DateTime>(type: "datetime2", nullable: true),
                    MA30 = table.Column<decimal>(type: "decimal(18,2)", nullable: true),
                    MA7 = table.Column<decimal>(type: "decimal(18,2)", nullable: true),
                    RegimeId = table.Column<string>(type: "nvarchar(50)", maxLength: 50, nullable: false),
                    Volatility = table.Column<decimal>(type: "decimal(18,8)", nullable: false)
                },
                constraints: table =>
                {
                    table.PrimaryKey("PK_DetectedRegimes", x => x.Id);
                });

            migrationBuilder.CreateTable(
                name: "MarketAssets",
                columns: table => new
                {
                    Id = table.Column<Guid>(type: "uniqueidentifier", nullable: false),
                    ExternalId = table.Column<string>(type: "nvarchar(64)", maxLength: 64, nullable: false),
                    IsEnabled = table.Column<bool>(type: "bit", nullable: false, defaultValue: true),
                    Name = table.Column<string>(type: "nvarchar(128)", maxLength: 128, nullable: false),
                    QuoteCurrency = table.Column<string>(type: "nvarchar(16)", maxLength: 16, nullable: false),
                    Symbol = table.Column<string>(type: "nvarchar(16)", maxLength: 16, nullable: false)
                },
                constraints: table =>
                {
                    table.PrimaryKey("PK_MarketAssets", x => x.Id);
                });

            migrationBuilder.CreateTable(
                name: "RegimeNodes",
                columns: table => new
                {
                    Id = table.Column<string>(type: "nvarchar(50)", maxLength: 50, nullable: false),
                    Condition = table.Column<string>(type: "nvarchar(500)", maxLength: 500, nullable: false),
                    CreatedAt = table.Column<DateTime>(type: "datetime2", nullable: false, defaultValueSql: "SYSUTCDATETIME()"),
                    Description = table.Column<string>(type: "nvarchar(1000)", maxLength: 1000, nullable: false),
                    LookbackDays = table.Column<int>(type: "int", nullable: false),
                    Name = table.Column<string>(type: "nvarchar(200)", maxLength: 200, nullable: false)
                },
                constraints: table =>
                {
                    table.PrimaryKey("PK_RegimeNodes", x => x.Id);
                });

            migrationBuilder.CreateTable(
                name: "RuleEdges",
                columns: table => new
                {
                    Id = table.Column<int>(type: "int", nullable: false)
                        .Annotation("SqlServer:Identity", "1, 1"),
                    CreatedAt = table.Column<DateTime>(type: "datetime2", nullable: false, defaultValueSql: "SYSUTCDATETIME()"),
                    Parameters = table.Column<string>(type: "nvarchar(4000)", maxLength: 4000, nullable: true),
                    SourceNodeId = table.Column<string>(type: "nvarchar(50)", maxLength: 50, nullable: false),
                    TargetNodeId = table.Column<string>(type: "nvarchar(50)", maxLength: 50, nullable: false),
                    Type = table.Column<int>(type: "int", nullable: false)
                },
                constraints: table =>
                {
                    table.PrimaryKey("PK_RuleEdges", x => x.Id);
                });

            migrationBuilder.CreateTable(
                name: "RuleNodes",
                columns: table => new
                {
                    Id = table.Column<string>(type: "nvarchar(50)", maxLength: 50, nullable: false),
                    Category = table.Column<int>(type: "int", nullable: false),
                    CreatedAt = table.Column<DateTime>(type: "datetime2", nullable: false, defaultValueSql: "SYSUTCDATETIME()"),
                    Description = table.Column<string>(type: "nvarchar(1000)", maxLength: 1000, nullable: false),
                    IsActive = table.Column<bool>(type: "bit", nullable: false, defaultValue: true),
                    Name = table.Column<string>(type: "nvarchar(200)", maxLength: 200, nullable: false),
                    Severity = table.Column<int>(type: "int", nullable: false),
                    Threshold = table.Column<decimal>(type: "decimal(18,8)", nullable: true),
                    Unit = table.Column<string>(type: "nvarchar(50)", maxLength: 50, nullable: true),
                    UpdatedAt = table.Column<DateTime>(type: "datetime2", nullable: true)
                },
                constraints: table =>
                {
                    table.PrimaryKey("PK_RuleNodes", x => x.Id);
                });

            migrationBuilder.CreateTable(
                name: "DecisionLogs",
                columns: table => new
                {
                    Id = table.Column<int>(type: "int", nullable: false)
                        .Annotation("SqlServer:Identity", "1, 1"),
                    AgentId = table.Column<Guid>(type: "uniqueidentifier", nullable: false),
                    Action = table.Column<string>(type: "nvarchar(20)", maxLength: 20, nullable: false),
                    Asset = table.Column<string>(type: "nvarchar(20)", maxLength: 20, nullable: true),
                    CitedRuleIds = table.Column<string>(type: "nvarchar(500)", maxLength: 500, nullable: false),
                    CreatedAt = table.Column<DateTime>(type: "datetime2", nullable: false, defaultValueSql: "SYSUTCDATETIME()"),
                    DetectedRegime = table.Column<string>(type: "nvarchar(50)", maxLength: 50, nullable: false),
                    MarketConditions = table.Column<string>(type: "nvarchar(max)", nullable: false),
                    PortfolioValueAfter = table.Column<decimal>(type: "decimal(18,2)", nullable: false),
                    PortfolioValueBefore = table.Column<decimal>(type: "decimal(18,2)", nullable: false),
                    Quantity = table.Column<decimal>(type: "decimal(18,8)", nullable: true),
                    Rationale = table.Column<string>(type: "nvarchar(max)", nullable: false),
                    SubgraphSnapshot = table.Column<string>(type: "nvarchar(max)", nullable: false),
                    Timestamp = table.Column<DateTime>(type: "datetime2", nullable: false),
                    ValidationErrors = table.Column<string>(type: "nvarchar(max)", nullable: true),
                    WasValidated = table.Column<bool>(type: "bit", nullable: false, defaultValue: true)
                },
                constraints: table =>
                {
                    table.PrimaryKey("PK_DecisionLogs", x => x.Id);
                    table.ForeignKey(
                        name: "FK_DecisionLogs_Agents_AgentId",
                        column: x => x.AgentId,
                        principalTable: "Agents",
                        principalColumn: "Id",
                        onDelete: ReferentialAction.Cascade);
                });

            migrationBuilder.CreateTable(
                name: "Portfolios",
                columns: table => new
                {
                    Id = table.Column<Guid>(type: "uniqueidentifier", nullable: false, defaultValueSql: "NEWID()"),
                    AgentId = table.Column<Guid>(type: "uniqueidentifier", nullable: false),
                    BaseCurrency = table.Column<string>(type: "nvarchar(16)", maxLength: 16, nullable: false, defaultValue: "USD"),
                    Cash = table.Column<decimal>(type: "decimal(18,8)", nullable: false, defaultValue: 0m)
                },
                constraints: table =>
                {
                    table.PrimaryKey("PK_Portfolios", x => x.Id);
                    table.CheckConstraint("CK_Portfolio_Cash_NonNegative", "[Cash] >= 0");
                    table.ForeignKey(
                        name: "FK_Portfolios_Agents_AgentId",
                        column: x => x.AgentId,
                        principalTable: "Agents",
                        principalColumn: "Id",
                        onDelete: ReferentialAction.Cascade);
                });

            migrationBuilder.CreateTable(
                name: "MarketCandles",
                columns: table => new
                {
                    Id = table.Column<Guid>(type: "uniqueidentifier", nullable: false),
                    Close = table.Column<decimal>(type: "decimal(18,8)", nullable: false),
                    High = table.Column<decimal>(type: "decimal(18,8)", nullable: false),
                    Low = table.Column<decimal>(type: "decimal(18,8)", nullable: false),
                    MarketAssetId = table.Column<Guid>(type: "uniqueidentifier", nullable: false),
                    Open = table.Column<decimal>(type: "decimal(18,8)", nullable: false),
                    TimestampUtc = table.Column<DateTimeOffset>(type: "datetimeoffset", nullable: false),
                    Volume = table.Column<decimal>(type: "decimal(18,8)", nullable: false)
                },
                constraints: table =>
                {
                    table.PrimaryKey("PK_MarketCandles", x => x.Id);
                    table.CheckConstraint("CK_MarketCandle_PricesPositive", "[Open] > 0 AND [High] > 0 AND [Low] > 0 AND [Close] > 0");
                    table.CheckConstraint("CK_MarketCandle_VolumeNonNegative", "[Volume] >= 0");
                    table.ForeignKey(
                        name: "FK_MarketCandles_MarketAssets_MarketAssetId",
                        column: x => x.MarketAssetId,
                        principalTable: "MarketAssets",
                        principalColumn: "Id",
                        onDelete: ReferentialAction.Cascade);
                });

            migrationBuilder.CreateTable(
                name: "EquitySnapshots",
                columns: table => new
                {
                    Id = table.Column<Guid>(type: "uniqueidentifier", nullable: false),
                    PortfolioId = table.Column<Guid>(type: "uniqueidentifier", nullable: false),
                    BatchId = table.Column<Guid>(type: "uniqueidentifier", nullable: true),
                    CapturedAt = table.Column<DateTimeOffset>(type: "datetimeoffset", nullable: false),
                    CashValue = table.Column<decimal>(type: "decimal(18,8)", nullable: false),
                    PositionsValue = table.Column<decimal>(type: "decimal(18,8)", nullable: false),
                    TotalValue = table.Column<decimal>(type: "decimal(18,8)", nullable: false),
                    UnrealizedPnL = table.Column<decimal>(type: "decimal(18,8)", nullable: false)
                },
                constraints: table =>
                {
                    table.PrimaryKey("PK_EquitySnapshots", x => x.Id);
                    table.ForeignKey(
                        name: "FK_EquitySnapshots_Portfolios_PortfolioId",
                        column: x => x.PortfolioId,
                        principalTable: "Portfolios",
                        principalColumn: "Id",
                        onDelete: ReferentialAction.Cascade);
                });

            migrationBuilder.CreateTable(
                name: "Positions",
                columns: table => new
                {
                    Id = table.Column<Guid>(type: "uniqueidentifier", nullable: false),
                    AverageEntryPrice = table.Column<decimal>(type: "decimal(18,8)", nullable: false),
                    MarketAssetId = table.Column<Guid>(type: "uniqueidentifier", nullable: false),
                    PortfolioId = table.Column<Guid>(type: "uniqueidentifier", nullable: false),
                    Quantity = table.Column<decimal>(type: "decimal(18,8)", nullable: false)
                },
                constraints: table =>
                {
                    table.PrimaryKey("PK_Positions", x => x.Id);
                    table.CheckConstraint("CK_Position_AverageEntryPrice_NonNegative", "[AverageEntryPrice] >= 0");
                    table.CheckConstraint("CK_Position_Quantity_NonNegative", "[Quantity] >= 0");
                    table.ForeignKey(
                        name: "FK_Positions_MarketAssets_MarketAssetId",
                        column: x => x.MarketAssetId,
                        principalTable: "MarketAssets",
                        principalColumn: "Id",
                        onDelete: ReferentialAction.Restrict);
                    table.ForeignKey(
                        name: "FK_Positions_Portfolios_PortfolioId",
                        column: x => x.PortfolioId,
                        principalTable: "Portfolios",
                        principalColumn: "Id",
                        onDelete: ReferentialAction.Cascade);
                });

            migrationBuilder.CreateTable(
                name: "Trades",
                columns: table => new
                {
                    Id = table.Column<Guid>(type: "uniqueidentifier", nullable: false),
                    DecisionLogId = table.Column<int>(type: "int", nullable: true),
                    MarketAssetId = table.Column<Guid>(type: "uniqueidentifier", nullable: false),
                    PortfolioId = table.Column<Guid>(type: "uniqueidentifier", nullable: false),
                    ExecutedAt = table.Column<DateTimeOffset>(type: "datetimeoffset", nullable: false),
                    Price = table.Column<decimal>(type: "decimal(18,8)", nullable: false),
                    Quantity = table.Column<decimal>(type: "decimal(18,8)", nullable: false),
                    Side = table.Column<int>(type: "int", nullable: false)
                },
                constraints: table =>
                {
                    table.PrimaryKey("PK_Trades", x => x.Id);
                    table.CheckConstraint("CK_Trade_Price_Positive", "[Price] > 0");
                    table.CheckConstraint("CK_Trade_Quantity_Positive", "[Quantity] > 0");
                    table.ForeignKey(
                        name: "FK_Trades_DecisionLogs_DecisionLogId",
                        column: x => x.DecisionLogId,
                        principalTable: "DecisionLogs",
                        principalColumn: "Id");
                    table.ForeignKey(
                        name: "FK_Trades_MarketAssets_MarketAssetId",
                        column: x => x.MarketAssetId,
                        principalTable: "MarketAssets",
                        principalColumn: "Id",
                        onDelete: ReferentialAction.Restrict);
                    table.ForeignKey(
                        name: "FK_Trades_Portfolios_PortfolioId",
                        column: x => x.PortfolioId,
                        principalTable: "Portfolios",
                        principalColumn: "Id",
                        onDelete: ReferentialAction.Cascade);
                });

            migrationBuilder.InsertData(
                table: "Agents",
                columns: new[] { "Id", "CreatedAt", "DeploymentKey", "Instructions", "IsActive", "ModelProvider", "Name", "Strategy" },
                values: new object[,]
                {
                    { new Guid("44444444-0000-4444-0000-444444444444"), new DateTimeOffset(new DateTime(2026, 11, 8, 12, 37, 39, 293, DateTimeKind.Unspecified).AddTicks(8380), new TimeSpan(0, 0, 0, 0, 0)), null, "ML model using technical indicators for trading decisions with explainability signals.", true, "CustomML", "Custom ML", "Technical indicator-driven ML model with RSI, MACD, and Bollinger signals" },
                    { new Guid("55555555-0000-5555-0000-555555555555"), new DateTimeOffset(new DateTime(2026, 11, 8, 12, 37, 39, 293, DateTimeKind.Unspecified).AddTicks(8380), new TimeSpan(0, 0, 0, 0, 0)), "GPT4oMini", "You are a balanced trader. Combine fundamental analysis, market sentiment, and technical indicators to make well-rounded trading decisions.", true, "AzureOpenAI", "GPT-4o-mini", "Multi-factor analysis with sentiment and on-chain data" },
                    { new Guid("66666666-0000-6666-0000-666666666666"), new DateTimeOffset(new DateTime(2026, 11, 8, 12, 37, 39, 293, DateTimeKind.Unspecified).AddTicks(8390), new TimeSpan(0, 0, 0, 0, 0)), "GPT41Nano", "You are a fast-acting trader. Use technical indicators to make quick, data-driven trading decisions. Favor clear signals over complex analysis.", true, "AzureOpenAI", "GPT-4.1-nano", "Fast, cost-efficient trading with technical signal focus" }
                });

            migrationBuilder.InsertData(
                table: "MarketAssets",
                columns: new[] { "Id", "ExternalId", "IsEnabled", "Name", "QuoteCurrency", "Symbol" },
                values: new object[,]
                {
                    { new Guid("b1fa9f8a-626b-4253-9a5d-0c9c9fb5c9fd"), "ethereum", true, "Ethereum", "USD", "ETH" },
                    { new Guid("c3d4b060-55bb-4e48-8f04-3452ec0c9d4c"), "bitcoin", true, "Bitcoin", "USD", "BTC" }
                });

            migrationBuilder.InsertData(
                table: "RegimeNodes",
                columns: new[] { "Id", "Condition", "CreatedAt", "Description", "LookbackDays", "Name" },
                values: new object[,]
                {
                    { "BEARISH", "ma_7d < ma_30d", new DateTime(2026, 11, 8, 12, 37, 39, 293, DateTimeKind.Utc).AddTicks(8430), "7-day MA < 30-day MA", 30, "Bearish Trend" },
                    { "BULLISH", "ma_7d > ma_30d", new DateTime(2026, 11, 8, 12, 37, 39, 293, DateTimeKind.Utc).AddTicks(8430), "7-day MA > 30-day MA", 30, "Bullish Trend" },
                    { "STABLE", "volatility_7d < 0.02", new DateTime(2026, 11, 8, 12, 37, 39, 293, DateTimeKind.Utc).AddTicks(8430), "Daily volatility < 2%", 7, "Stable Market" },
                    { "VOLATILE", "volatility_7d > 0.05", new DateTime(2026, 11, 8, 12, 37, 39, 293, DateTimeKind.Utc).AddTicks(8430), "Daily volatility > 5%", 7, "Volatile Market" }
                });

            migrationBuilder.InsertData(
                table: "RuleEdges",
                columns: new[] { "Id", "CreatedAt", "Parameters", "SourceNodeId", "TargetNodeId", "Type" },
                values: new object[,]
                {
                    { 1, new DateTime(2026, 11, 8, 12, 37, 39, 293, DateTimeKind.Utc).AddTicks(8430), null, "VOLATILE", "R003", 0 },
                    { 2, new DateTime(2026, 11, 8, 12, 37, 39, 293, DateTimeKind.Utc).AddTicks(8430), "{\"threshold\": 200.0}", "VOLATILE", "R002", 2 },
                    { 3, new DateTime(2026, 11, 8, 12, 37, 39, 293, DateTimeKind.Utc).AddTicks(8430), "{\"threshold\": 0.6}", "BULLISH", "R001", 1 },
                    { 4, new DateTime(2026, 11, 8, 12, 37, 39, 293, DateTimeKind.Utc).AddTicks(8430), "{\"threshold\": 0.3}", "BEARISH", "R001", 2 },
                    { 5, new DateTime(2026, 11, 8, 12, 37, 39, 293, DateTimeKind.Utc).AddTicks(8430), null, "Asset:BTC", "R001", 4 },
                    { 6, new DateTime(2026, 11, 8, 12, 37, 39, 293, DateTimeKind.Utc).AddTicks(8430), null, "Asset:ETH", "R001", 4 }
                });

            migrationBuilder.InsertData(
                table: "RuleNodes",
                columns: new[] { "Id", "Category", "CreatedAt", "Description", "IsActive", "Name", "Severity", "Threshold", "Unit", "UpdatedAt" },
                values: new object[,]
                {
                    { "R001", 0, new DateTime(2026, 11, 8, 12, 37, 39, 293, DateTimeKind.Utc).AddTicks(8430), "No single position should exceed 50% of total portfolio value", true, "MaxPositionSize", 1, 0.5m, "percentage", null },
                    { "R002", 1, new DateTime(2026, 11, 8, 12, 37, 39, 293, DateTimeKind.Utc).AddTicks(8430), "Maintain minimum $100 cash buffer for trading costs", true, "MinCashReserve", 2, 100.0m, "dollars", null },
                    { "R003", 0, new DateTime(2026, 11, 8, 12, 37, 39, 293, DateTimeKind.Utc).AddTicks(8430), "Reduce exposure when daily volatility exceeds 5%", true, "VolatilityStop", 1, 0.05m, "percentage", null },
                    { "R004", 4, new DateTime(2026, 11, 8, 12, 37, 39, 293, DateTimeKind.Utc).AddTicks(8430), "Exit all positions if portfolio drops 20% from peak", true, "MaxDrawdown", 0, 0.2m, "percentage", null },
                    { "R005", 2, new DateTime(2026, 11, 8, 12, 37, 39, 293, DateTimeKind.Utc).AddTicks(8430), "Hold at least 2 different assets when invested", true, "DiversificationRule", 2, 2.0m, "count", null }
                });

            migrationBuilder.InsertData(
                table: "MarketCandles",
                columns: new[] { "Id", "Close", "High", "Low", "MarketAssetId", "Open", "TimestampUtc", "Volume" },
                values: new object[,]
                {
                    { new Guid("44444444-4444-4444-4444-444444444444"), 47200m, 47500m, 46500m, new Guid("c3d4b060-55bb-4e48-8f04-3452ec0c9d4c"), 47000m, new DateTimeOffset(new DateTime(2024, 1, 1, 0, 0, 0, 0, DateTimeKind.Unspecified), new TimeSpan(0, 0, 0, 0, 0)), 1250m },
                    { new Guid("55555555-5555-5555-5555-555555555555"), 3235m, 3250m, 3150m, new Guid("b1fa9f8a-626b-4253-9a5d-0c9c9fb5c9fd"), 3200m, new DateTimeOffset(new DateTime(2024, 1, 1, 0, 0, 0, 0, DateTimeKind.Unspecified), new TimeSpan(0, 0, 0, 0, 0)), 8500m }
                });

            migrationBuilder.CreateIndex(
                name: "IX_DecisionLogs_AgentId_Timestamp",
                table: "DecisionLogs",
                columns: new[] { "AgentId", "Timestamp" });

            migrationBuilder.CreateIndex(
                name: "IX_DecisionLogs_DetectedRegime",
                table: "DecisionLogs",
                column: "DetectedRegime");

            migrationBuilder.CreateIndex(
                name: "IX_DetectedRegimes_Asset_DetectedAt",
                table: "DetectedRegimes",
                columns: new[] { "Asset", "DetectedAt" });

            migrationBuilder.CreateIndex(
                name: "IX_EquitySnapshots_PortfolioId_CapturedAt",
                table: "EquitySnapshots",
                columns: new[] { "PortfolioId", "CapturedAt" });

            migrationBuilder.CreateIndex(
                name: "IX_MarketAssets_Symbol",
                table: "MarketAssets",
                column: "Symbol",
                unique: true);

            migrationBuilder.CreateIndex(
                name: "IX_MarketCandles_MarketAssetId_TimestampUtc",
                table: "MarketCandles",
                columns: new[] { "MarketAssetId", "TimestampUtc" },
                unique: true);

            migrationBuilder.CreateIndex(
                name: "IX_Portfolios_AgentId",
                table: "Portfolios",
                column: "AgentId",
                unique: true);

            migrationBuilder.CreateIndex(
                name: "IX_Positions_MarketAssetId",
                table: "Positions",
                column: "MarketAssetId");

            migrationBuilder.CreateIndex(
                name: "IX_Positions_PortfolioId_MarketAssetId",
                table: "Positions",
                columns: new[] { "PortfolioId", "MarketAssetId" },
                unique: true);

            migrationBuilder.CreateIndex(
                name: "IX_RuleEdges_SourceNodeId",
                table: "RuleEdges",
                column: "SourceNodeId");

            migrationBuilder.CreateIndex(
                name: "IX_RuleEdges_TargetNodeId",
                table: "RuleEdges",
                column: "TargetNodeId");

            migrationBuilder.CreateIndex(
                name: "IX_Trades_DecisionLogId",
                table: "Trades",
                column: "DecisionLogId");

            migrationBuilder.CreateIndex(
                name: "IX_Trades_MarketAssetId",
                table: "Trades",
                column: "MarketAssetId");

            migrationBuilder.CreateIndex(
                name: "IX_Trades_PortfolioId",
                table: "Trades",
                column: "PortfolioId");
        }
    }
}
