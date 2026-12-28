using ManagerServer.Model;
using ManagerServer.Helpers;
using System.Linq;

namespace ManagerServer
{
    internal static class AccountingPeriodValidation
    {
        internal static string GetError(Database database, Model.Object previous, Model.Object current)
        {
            var lockDate = database.Single<LockDate>().GetLockDate();
            if (!lockDate.HasValue) return null;

            var date = lockDate.Value;
            var operation = current == null ? "deleted" : "created or updated";

            if (current is Transaction || previous is Transaction)
            {
                var before = (previous as Transaction)?.GetGeneralLedgerTransactions(database) ?? [];
                var after = (current as Transaction)?.CreateGeneralLedgerTransactions(database) ?? [];
                var lockedBefore = before.Where(x => x.Date <= date).Select(x => x.GetHashCode2()).Order();
                var lockedAfter = after.Where(x => x.Date <= date).Select(x => x.GetHashCode2()).Order();
                if (!lockedBefore.SequenceEqual(lockedAfter))
                    return $"No transaction dated before lock date ({date.ToLocalShortDisplayString()}) can be {operation}.";
            }

            if ((previous is ExchangeRate oldRate && oldRate.Date <= date) || (current is ExchangeRate newRate && newRate.Date <= date))
                return $"No exchange rate dated before lock date ({date.ToLocalShortDisplayString()}) can be {operation}.";

            if ((previous is InventoryUnitCost oldCost && oldCost.Date <= date) || (current is InventoryUnitCost newCost && newCost.Date <= date))
                return $"No inventory unit cost dated before lock date ({date.ToLocalShortDisplayString()}) can be {operation}.";

            return null;
        }
    }
}
