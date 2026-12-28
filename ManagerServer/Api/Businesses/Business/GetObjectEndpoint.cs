using Org.BouncyCastle.Tls;
using ManagerServer.Endpoints;
using System;
using System.Collections.Generic;
using System.Text;

namespace ManagerServer.Api.Businesses.Business
{
    internal abstract class GetObjectEndpoint<T> : AuthorizedEndpoint<T> where T : Model.Object, new()
    {
        [InheritedProtoMember(1)] public Guid? Key { get; set; }

        public override T AuthorizedHandle()
        {
            if (!Key.HasValue || Key.Value == Guid.Empty) throw new BadRequestException("A non-empty object key is required.");
            var business = GetApplicationData().Businesses.Get(Business);
            var permissionNamespace = GetPermissionNamespace();
            if (Key == Model.Object.GetGuidByType(typeof(T)) && business.Exists<T>() && (permissionNamespace == null || UserPermissions.CanCreate(permissionNamespace)))
                return business.Single<T>();
            return business.SingleOrDefault<T>(Key);
        }
    }
}
