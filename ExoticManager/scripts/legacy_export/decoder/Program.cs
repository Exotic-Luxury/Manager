using System.Collections;
using System.Globalization;
using System.Reflection;
using System.Runtime.Loader;
using System.Text.Json;
using ManagerServer;
using ManagerServer.Model;
using ProtoBuf;
using LegacyObject = ManagerServer.Model.Object;

AssemblyLoadContext.Default.Resolving += (_, name) =>
{
    var path = Path.Combine(AppContext.BaseDirectory, name.Name + ".dll");
    return File.Exists(path) ? AssemblyLoadContext.Default.LoadFromAssemblyPath(path) : null;
};

if (args.Length != 2)
    throw new ArgumentException("Usage: Decoder <raw.json> <decoded.json>");

var options = new JsonSerializerOptions { PropertyNamingPolicy = JsonNamingPolicy.SnakeCaseLower };
var input = JsonSerializer.Deserialize<Input>(File.ReadAllText(args[0]), options)!;
var records = new List<object>();
var prototypes = new Dictionary<Guid, LegacyObject>();
var objects = new TypePartitionedDictionary<Guid, LegacyObject>();
var failures = new List<object>();

LegacyObject Decode(Guid type, byte[] content, Guid id, long ticks)
{
    var modelType = LegacyObject.GetTypeByGuid(type);
    if (modelType == null) return null;
    var item = content.Length == 0
        ? (LegacyObject)Activator.CreateInstance(modelType)
        : (LegacyObject)Serializer.NonGeneric.Deserialize(modelType, content);
    item.Key = id;
    item.Timestamp = ticks;
    return item;
}

// Serialize only persisted Protobuf properties; GUID-keyed dictionaries become arrays.
object Normalize(object value)
{
    if (value == null) return null;
    if (value is string || value is bool || value is Guid || value is DateTime) return value;
    if (value is decimal number) return number.ToString(CultureInfo.InvariantCulture);
    if (value is byte[] bytes) return Convert.ToBase64String(bytes);
    var type = value.GetType();
    if (type.IsEnum) return JsonNamingPolicy.SnakeCaseLower.ConvertName(value.ToString());
    if (type.IsPrimitive) return value;
    if (value is IDictionary map)
    {
        var pairs = new List<object>();
        foreach (DictionaryEntry entry in map)
            pairs.Add(new { key = Normalize(entry.Key), value = Normalize(entry.Value) });
        return pairs;
    }
    if (value is IEnumerable list) return list.Cast<object>().Select(Normalize).ToArray();

    return type.GetProperties(BindingFlags.Public | BindingFlags.NonPublic | BindingFlags.Instance)
        .Where(p => p.GetCustomAttribute<ProtoMemberAttribute>() != null && p.GetIndexParameters().Length == 0)
        .ToDictionary(p => JsonNamingPolicy.SnakeCaseLower.ConvertName(p.Name).Replace("__", "_"),
                      p => Normalize(p.GetValue(value)));
}

foreach (var row in input.Objects)
{
    LegacyObject item = null;
    try
    {
        item = Decode(row.TypeId, row.Content, row.Id, row.Ticks);
        if (item != null)
        {
            if (row.Id == row.TypeId) prototypes.Add(row.Id, item);
            else objects.Add(row.Id, item);
        }
    }
    catch (Exception ex)
    {
        failures.Add(new { id = row.Id, error = ex.GetType().Name });
    }
    var data = item == null ? null : Normalize(item);
    records.Add(new {
        id = row.Id, type_id = row.TypeId,
        type = item == null ? "unknown" : JsonNamingPolicy.SnakeCaseLower.ConvertName(item.GetType().Name),
        ticks = row.Ticks, prototype = row.Id == row.TypeId, data
    });
}
var history = new List<object>();
foreach (var row in input.Changes)
{
    object BeforeOrAfter(Guid type, byte[] content)
    {
        if (type == Guid.Empty) return null;
        try { return Normalize(Decode(type, content ?? [], row.ObjectId, row.Ticks)); }
        catch { return null; }
    }
    string Kind(Guid key) {
        if (key == Guid.Empty) return null;
        var type = LegacyObject.GetTypeByGuid(key);
        return type == null ? "unknown" : JsonNamingPolicy.SnakeCaseLower.ConvertName(type.Name);
    }
    history.Add(new { id = row.Id, before_kind = Kind(row.BeforeType), after_kind = Kind(row.AfterType),
        before = BeforeOrAfter(row.BeforeType, row.Before),
        after = BeforeOrAfter(row.AfterType, row.After) });
}

var database = new Database();
database.SetData(prototypes, objects, new Dictionary<Guid, long>(), failures.Count > 0);
var postings = new List<object>();
var investmentValues = new List<object>();
var accounts = new Dictionary<Guid, object>();
var documents = new List<object>();
var baseCurrency = database.Single<BaseCurrency>();
var schemaVersion = database.Single<Schema>().Version;
var supportedSchema = typeof(Upgrade).GetMethods(BindingFlags.Static | BindingFlags.NonPublic)
    .Where(method => method.Name.StartsWith("Upgrade"))
    .Select(method => int.Parse(method.Name["Upgrade".Length..], CultureInfo.InvariantCulture)).Max() + 1;
if (schemaVersion != supportedSchema)
    failures.Add(new { error = "schema_version_mismatch", source_version = schemaVersion, supported_version = supportedSchema });

void AddAccount(IGeneralLedgerAccount account)
{
    if (account == null || accounts.ContainsKey(account.Key)) return;
    var group = account.GetType().GetProperty("Group")?.GetValue(account);
    accounts.Add(account.Key, new {
        id = account.Key, code = account.GetCode(), name = account.GetName(), group,
        type = JsonNamingPolicy.SnakeCaseLower.ConvertName(account.GetType().Name),
        income_statement = account.IsProfitAndLossAccount,
        receivable = account.IsAccountsReceivable, payable = account.IsAccountsPayable,
        bank = account.IsCashAtBank, inventory = account.IsInventoryOnHand
    });
}
AddAccount(database.Single<BalanceSheetAccountsReceivableAccount>());
AddAccount(database.Single<BalanceSheetAccountsPayableAccount>());
AddAccount(database.Single<BalanceSheetTaxPayableAccount>());
AddAccount(database.Single<BalanceSheetCashAtBankAccount>());
AddAccount(database.Single<BalanceSheetRetainedEarningsAccount>());
AddAccount(database.Single<BalanceSheetInventoryOnHandAccount>());
AddAccount(database.Single<ProfitAndLossStatementAccountInventoryPurchases>());
AddAccount(database.Single<ProfitAndLossStatementAccountInventorySales>());
AddAccount(database.Single<ProfitAndLossStatementAccountInventoryWriteOffs>());
AddAccount(database.Single<BalanceSheetInvestmentsAccount>());
AddAccount(database.Single<ProfitAndLossStatementCapitalGainsOnInvestments>());
AddAccount(database.Single<BalanceSheetCapitalAccountsAccount>());
AddAccount(database.Single<BalanceSheetSpecialAccountsAccount>());
AddAccount(database.Single<BalanceSheetFixedAssetsAtCostAccount>());
AddAccount(database.Single<BalanceSheetFixedAssetsAccumulatedDepreciationAccount>());
AddAccount(database.Single<ProfitAndLossStatementAccountFixedAssetDepreciation>());
AddAccount(database.Single<ProfitAndLossStatementAccountFixedAssetLossOnDisposal>());
AddAccount(database.Single<BalanceSheetIntangibleAssetsAtCostAccount>());
AddAccount(database.Single<BalanceSheetIntangibleAssetsAccumulatedAmortizationAccount>());
AddAccount(database.Single<ProfitAndLossStatementAccountIntangibleAssetsAmortization>());
AddAccount(database.Single<ProfitAndLossStatementAccountIntangibleAssetsGainsLossOnDisposal>());
// A catalog may have been created before its first transaction. Include the native default
// accounts required to operate the catalog even when those accounts have no stored movements.
if (objects.OfType<Employee>().Any()) AddAccount(database.Single<BalanceSheetEmployeeClearingAccount>());
if (objects.OfType<ExpenseClaimsPayer>().Any()) AddAccount(database.Single<BalanceSheetExpenseClaimsAccount>());
if (objects.OfType<Investment>().Any()) AddAccount(database.Single<ProfitAndLossStatementCapitalGainsOnInvestments>());
if (objects.OfType<CapitalAccount>().Any()) AddAccount(database.Single<BalanceSheetCapitalAccountsAccount>());
if (objects.OfType<SpecialAccount>().Any()) AddAccount(database.Single<BalanceSheetSpecialAccountsAccount>());
if (objects.OfType<FixedAsset>().Any())
{
    AddAccount(database.Single<BalanceSheetFixedAssetsAtCostAccount>());
    AddAccount(database.Single<BalanceSheetFixedAssetsAccumulatedDepreciationAccount>());
    AddAccount(database.Single<ProfitAndLossStatementAccountFixedAssetDepreciation>());
    AddAccount(database.Single<ProfitAndLossStatementAccountFixedAssetLossOnDisposal>());
}
if (objects.OfType<IntangibleAsset>().Any())
{
    AddAccount(database.Single<BalanceSheetIntangibleAssetsAtCostAccount>());
    AddAccount(database.Single<BalanceSheetIntangibleAssetsAccumulatedAmortizationAccount>());
}
foreach (var item in objects.OfType<LegacyObject>().Concat(prototypes.Values))
    if (item is IGeneralLedgerAccount account) AddAccount(account);

void AddPosting(Guid documentId, ManagerServer.Query.GeneralLedger.GeneralLedgerTransaction line)
{
    AddAccount(line.GeneralLedgerAccount);
    postings.Add(new {
        document_id = documentId, date = line.Date.ToString("yyyy-MM-dd"),
        account_id = line.GeneralLedgerAccount.Key, bank_id = line.BankAccount?.Key,
        clear_date = line.ClearDate?.ToString("yyyy-MM-dd"),
        customer_id = line.Customer?.Key, supplier_id = line.Supplier?.Key,
        inventory_item_id = line.InventoryItem?.Key, inventory_location_id = line.InventoryLocation?.Key,
        quantity = Normalize(line.Qty), quantity_on_hand = Normalize(line.QtyOnHand),
        is_inventory_cost = line.IsCostOfGoodsSold,
        sales_invoice_id = line.SalesInvoice?.Key, purchase_invoice_id = line.PurchaseInvoice?.Key,
        division_id = line.Division?.Key, project_id = line.Project?.Key, tax_code_id = line.TaxCode?.Key,
        fixed_asset_id = line.FixedAsset?.Key, intangible_asset_id = line.IntangibleAsset?.Key,
        investment_id = line.Investment?.Key, employee_id = line.Employee?.Key,
        expense_claim_payer_id = line.ExpenseClaimPayer?.Key, capital_account_id = line.CapitalAccount?.Key,
        capital_subaccount_id = line.CapitalSubaccount?.Key, special_account_id = line.SpecialAccount?.Key,
        inventory_kit_id = line.InventoryKit?.Key, is_landed_cost = line.IsLandingCost,
        fixed_asset_disposal = line.IsFixedAssetDisposalTransaction, intangible_asset_disposal = line.IsIntangibleAssetDisposalTransaction,
        base_amount = Normalize(line.BaseAmount), account_amount = Normalize(line.AccountAmount),
        transaction_amount = Normalize(line.TransactionAmount), account_currency_id = line.AccountCurrency?.Key,
        transaction_currency_id = line.TransactionCurrency?.Key, is_balancing = line.IsBalancing,
        is_tax = line.IsTaxTransaction, cash_basis_adjustment = line.CashBasisAdjustment,
        line_number = line.LineNumber
    });
}

try
{
    database.Precompute();
    foreach (var pair in database.GetGeneralLedgerTransactions().GetAll().OrderBy(p => p.Key))
    {
        foreach (var line in pair.Value.GetLines())
        {
            AddPosting(pair.Key, line);
        }
    }
    // The native reports value investments at the last positive quoted price as of each date.
    // Export the cumulative adjustment at every date that changes units, cost or that price.
    var investmentPrices = database.UnorderedOfType<InvestmentMarketPrice>()
        .Where(price => price.Investment.HasValue && price.MarketPrice > 0m)
        .GroupBy(price => price.Investment.Value).ToDictionary(group => group.Key, group => group.ToArray());
    var investmentLines = database.GetGeneralLedgerTransactions().GetAll().SelectMany(pair => pair.Value.GetLines())
        .Where(line => line.Transaction.IsGeneralLedgerTransaction() && line.GeneralLedgerAccount.IsControlAccountForInvestments && line.Investment != null)
        .GroupBy(line => line.Investment.Key).ToDictionary(group => group.Key, group => group.ToArray());
    foreach (var (investmentId, prices) in investmentPrices)
    {
        if (!investmentLines.TryGetValue(investmentId, out var lines)) continue;
        var movementsByDay = lines.GroupBy(line => line.Date.Date).ToDictionary(group => group.Key, group => group.ToArray());
        var pricesByDay = prices.GroupBy(price => price.Date.Date).ToDictionary(group => group.Key, group => group.First());
        var days = movementsByDay.Keys.Union(pricesByDay.Keys).OrderBy(day => day);
        var firstMovementDay = movementsByDay.Keys.Min();
        decimal cost = 0m, quantity = 0m;
        InvestmentMarketPrice activePrice = null;
        foreach (var day in days)
        {
            if (movementsByDay.TryGetValue(day, out var movements))
            {
                cost += movements.Sum(line => line.BaseAmount);
                quantity += movements.Sum(line => line.Qty ?? 0m);
            }
            if (pricesByDay.TryGetValue(day, out var quote)) activePrice = quote;
            if (activePrice == null || day < firstMovementDay) continue;
            var price = activePrice.GetMarketPriceInBaseCurrency(baseCurrency);
            if (!price.HasValue) continue;
            investmentValues.Add(new {
                investment_id = investmentId, price_id = activePrice.Key, date = day.ToString("yyyy-MM-dd"),
                cost = Normalize(cost), quantity = Normalize(quantity), market_price = Normalize(price.Value),
                valuation = Normalize(baseCurrency.Round(quantity * price.Value - cost))
            });
        }
    }
    // Manager's financial reports append disposals to the raw ledger using the asset-date aggregates.
    var aggregations = database.GetGeneralLedgerTransactions().GetAggregations();
    foreach (var asset in objects.OfType<FixedAsset>().Where(a => a.DisposedFixedAsset && a.DisposalDate.HasValue))
    {
        var date = asset.DisposalDate.Value;
        var cost = aggregations.GetFixedAssetAmount(asset.Key, DateTime.MinValue, date);
        var accumulated = aggregations.GetDepreciationAmount(asset.Key, DateTime.MinValue, date);
        var division = database.SingleOrDefault<Division>(asset.Division);
        void Add(IGeneralLedgerAccount account, decimal value) => AddPosting(asset.Key,
            new ManagerServer.Query.GeneralLedger.GeneralLedgerTransaction(database: database, date: date,
                transactionAmount: value, transactionCurrency: baseCurrency, generalLedgerAccount: account,
                fixedAsset: asset, trackingCode: division, isFixedAssetDisposalTransaction: true));
        Add(database.Single<BalanceSheetFixedAssetsAtCostAccount>(), -cost);
        Add(database.Single<BalanceSheetFixedAssetsAccumulatedDepreciationAccount>(), -accumulated);
        Add(database.SingleOrDefault<ProfitAndLossStatementAccount>(asset.CustomExpenseAccountForDisposal) as IGeneralLedgerAccount
            ?? database.Single<ProfitAndLossStatementAccountFixedAssetLossOnDisposal>(), cost + accumulated);
        documents.Add(new { id = asset.Key, due_date = (string)null, is_general_ledger = true, total = Normalize(Math.Abs(cost)) });
    }
    foreach (var asset in objects.OfType<IntangibleAsset>().Where(a => a.DisposedIntangibleAsset && a.DisposalDate.HasValue))
    {
        var date = asset.DisposalDate.Value;
        var cost = aggregations.GetIntangibleAssetAmount(asset.Key, DateTime.MinValue, date);
        var accumulated = aggregations.GetAmortizationAmount(asset.Key, DateTime.MinValue, date);
        var division = database.SingleOrDefault<Division>(asset.Division);
        void Add(IGeneralLedgerAccount account, decimal value) => AddPosting(asset.Key,
            new ManagerServer.Query.GeneralLedger.GeneralLedgerTransaction(database: database, date: date,
                transactionAmount: value, transactionCurrency: baseCurrency, generalLedgerAccount: account,
                intangibleAsset: asset, trackingCode: division, isIntangibleAssetDisposalTransaction: true));
        Add(database.Single<BalanceSheetIntangibleAssetsAtCostAccount>(), -cost);
        Add(database.Single<BalanceSheetIntangibleAssetsAccumulatedAmortizationAccount>(), -accumulated);
        Add(database.SingleOrDefault<ProfitAndLossStatementAccount>(asset.CustomExpenseAccountForDisposal) as IGeneralLedgerAccount
            ?? database.Single<ProfitAndLossStatementAccountIntangibleAssetsGainsLossOnDisposal>(), cost + accumulated);
        documents.Add(new { id = asset.Key, due_date = (string)null, is_general_ledger = true, total = Normalize(Math.Abs(cost)) });
    }
    foreach (var item in objects.OfType<Transaction>())
    {
        var lines = database.GetGeneralLedgerTransactions().GetGeneralLedgerTransactions(item) ?? [];
        string dueDate = item is SalesInvoice sale ? sale.GetDueDate().ToString("yyyy-MM-dd")
            : item is PurchaseInvoice purchase ? purchase.GetDueDate().ToString("yyyy-MM-dd") : null;
        documents.Add(new { id = item.Key, due_date = dueDate,
            is_general_ledger = item.IsGeneralLedgerTransaction(),
            total = Normalize(Math.Abs(lines.Where(x => x.IsBalancing).Sum(x => x.TransactionAmount))) });
    }
}
catch (Exception ex)
{
    failures.Add(new { error = "ledger_calculation_failed", detail = ex.GetType().Name });
}
var result = new {
    decoder_version = typeof(LegacyObject).Assembly.GetName().Version.ToString(),
    source_schema_version = schemaVersion, supported_schema_version = supportedSchema,
    base_currency = new { id = baseCurrency.Key, code = baseCurrency.Code,
        name = baseCurrency.Name, decimal_places = baseCurrency.DecimalPlaces ?? 2 },
    records, history, accounts = accounts.Values, postings, documents, investment_values = investmentValues, failures
};
File.WriteAllText(args[1], JsonSerializer.Serialize(result, options));

record ObjectRow(Guid Id, Guid TypeId, byte[] Content, long Ticks);
record ChangeRow(Guid Id, Guid ObjectId, long Ticks, Guid BeforeType, Guid AfterType, byte[] Before, byte[] After);
record Input(ObjectRow[] Objects, ChangeRow[] Changes);
