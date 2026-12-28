using ManagerServer.Authentication;
using System;
using System.Collections.Generic;
using System.Text;

namespace ManagerServer.Api.Businesses.Business
{
    internal abstract class DeleteObjectEndpoint<T> : AuthorizedEndpoint<bool> where T : Model.Object, new()
    {
        public Guid Key { get; set; }

        public override bool AuthorizedHandle()
        {
            var user = Context.GetManagerUser();
            var businesses = GetApplicationData().Businesses;
            var database = businesses.Get(Business);
            lock (database)
            {
                var previous = ObjectMutation.Find<T>(database, Key);
                if (previous == null) return true;
                ObjectMutation.ValidatePeriod(database, previous, null);
                businesses.Process(Business, Key, user.Username);
            }
            return true;
        }
    }
}
