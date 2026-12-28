using ManagerServer.Authentication;
using ManagerServer.Endpoints;
using System;
using System.Collections.Generic;
using System.Text;

namespace ManagerServer.Api.Businesses.Business
{
    internal abstract class PutObjectEndpoint<T> : AuthorizedEndpoint<bool> where T : Model.Object, new()
    {
        public Guid Key { get; set; }
        public T Value { get; set; }
        public long? ExpectedTimestamp { get; set; }

        public override bool AuthorizedHandle()
        {
            if (Value == null)
            {
                throw new BadRequestException($"Request body is missing a '{nameof(Value)}' property containing the {typeof(T).Name} to update.");
            }
            Value.Key = Key;
            var user = Context.GetManagerUser();
            var businesses = GetApplicationData().Businesses;
            var database = businesses.Get(Business);
            lock (database)
            {
                var previous = ObjectMutation.Find<T>(database, Key);
                if (previous == null) throw new BadRequestException($"No {typeof(T).Name} exists with the supplied key.");
                if (ExpectedTimestamp.HasValue && previous.Timestamp != ExpectedTimestamp.Value)
                    throw new BadRequestException("The object was modified by another operation. Reload it before saving.");
                ObjectMutation.ValidatePeriod(database, previous, Value);
                businesses.Process(Business, Value, user.Username);
            }
            return true;
        }
    }
}
