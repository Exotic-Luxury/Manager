using ManagerServer.Endpoints;
using System;

namespace ManagerServer.Api.Businesses.Business
{
    internal static class ObjectMutation
    {
        internal static T Find<T>(Database database, Guid key) where T : Model.Object, new()
        {
            if (key == Guid.Empty) throw new BadRequestException("A non-empty object key is required.");

            // Also guard the reserved keys used by singleton objects and form defaults.
            var reservedType = Model.Object.GetTypeByGuid(key);
            if (reservedType != null && reservedType != typeof(T))
                throw new BadRequestException($"The key does not belong to {typeof(T).Name}.");

            var stored = database.SingleOrDefault(key) ?? (reservedType == typeof(T) ? database.Single(key) : null);
            if (stored != null && stored.GetType() != typeof(T))
                throw new BadRequestException($"The key does not belong to {typeof(T).Name}.");

            return stored as T;
        }

        internal static void ValidatePeriod(Database database, Model.Object previous, Model.Object current)
        {
            var error = AccountingPeriodValidation.GetError(database, previous, current);
            if (error != null) throw new BadRequestException(error);
        }
    }
}
