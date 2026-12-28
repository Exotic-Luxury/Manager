namespace ManagerServer.Api.Businesses.Business
{
    internal abstract class GetSingletonObjectEndpoint<T> : AuthorizedEndpoint<T> where T : Model.Object, new()
    {
        public override T AuthorizedHandle()
        {
            var permissionNamespace = GetPermissionNamespace();
            Context.Response.Headers["Manager-Can-Update"] = (permissionNamespace == null || UserPermissions.CanUpdate(permissionNamespace)) ? "true" : "false";
            return GetApplicationData().Businesses.Get(Business).Single<T>();
        }
    }
}
