using ManagerServer.Authentication;
using ManagerServer.Endpoints;

namespace ManagerServer.Api.Businesses.Business
{
    internal abstract class PutSingletonObjectEndpoint<T> : AuthorizedEndpoint<bool> where T : Model.Object, new()
    {
        public T Value { get; set; }
        public long? ExpectedTimestamp { get; set; }

        public override bool AuthorizedHandle()
        {
            if (Value == null)
            {
                throw new BadRequestException($"Request body is missing a '{nameof(Value)}' property containing the {typeof(T).Name} to update.");
            }
            Value.Key = Model.Object.GetGuidByType(typeof(T));
            var user = Context.GetManagerUser();
            var businesses = GetApplicationData().Businesses;
            var database = businesses.Get(Business);
            lock (database)
            {
                if (ExpectedTimestamp.HasValue && database.Single<T>().Timestamp != ExpectedTimestamp.Value)
                    throw new BadRequestException("The object was modified by another operation. Reload it before saving.");
                businesses.Process(Business, Value, user.Username);
            }
            return true;
        }
    }
}
