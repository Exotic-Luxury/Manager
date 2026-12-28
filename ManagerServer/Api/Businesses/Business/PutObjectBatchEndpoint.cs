using ManagerServer.Authentication;
using ManagerServer.Endpoints;
using System;
using System.Collections.Generic;
using System.Linq;
using System.Text;

namespace ManagerServer.Api.Businesses.Business
{
    internal abstract class PutObjectBatchEndpoint<T> : AuthorizedEndpoint<bool> where T : Model.Object, new()
    {
        public KeyValuePair<Guid, T>[] Values { get; set; }

        public override bool AuthorizedHandle()
        {
            if (Values == null)
            {
                throw new BadRequestException($"Request body is missing a '{nameof(Values)}' property containing the {typeof(T).Name} batch to update.");
            }            

            if (Values.Select(x => x.Key).Distinct().Count() != Values.Length)
                throw new BadRequestException("A batch cannot contain duplicate object keys.");

            var businesses = GetApplicationData().Businesses;
            var database = businesses.Get(Business);
            lock (database)
            {
                var actions = new List<ApplicationData.Action>();
                foreach (var e in Values)
                {
                    var previous = ObjectMutation.Find<T>(database, e.Key);
                    if (e.Value == null)
                    {
                        var permissionNamespace = GetPermissionNamespace();
                        if (permissionNamespace != null && !UserPermissions.CanDelete(permissionNamespace))
                            throw new ForbiddenException("The user lacks permission to delete objects in this batch.");
                        if (previous == null) continue;
                        ObjectMutation.ValidatePeriod(database, previous, null);
                        actions.Add(new ApplicationData.DeleteAction(e.Key));
                    }
                    else
                    {
                        if (previous == null) throw new BadRequestException($"No {typeof(T).Name} exists with the supplied key.");
                        e.Value.Key = e.Key;
                        ObjectMutation.ValidatePeriod(database, previous, e.Value);
                        actions.Add(new ApplicationData.CreateOrUpdateAction(e.Value));
                    }
                }
                var user = Context.GetManagerUser();
                businesses.Process(Business, actions.ToArray(), user.Username);
            }
            return true;
        }
    }
}
