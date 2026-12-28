using ManagerServer.Api;
using System;
using System.Collections.Generic;
using System.ComponentModel;
using System.Linq;

namespace ManagerServer.Api.Businesses.Business
{
    internal abstract class GetObjectBatchEndpoint<T, TGet, TPost, TPut, TDelete> : AuthorizedEndpoint<BusinessObjectsResource<T>>
        where T : Model.Object, new()
        where TGet : GetObjectEndpoint<T>, new()
        where TPost : PostObjectEndpoint<T>, new()
        where TPut : PutObjectEndpoint<T>, new()
        where TDelete : DeleteObjectEndpoint<T>, new()
    {
        [Description("Specify how many items should be skipped")]
        [InheritedProtoMember(200)] public int? Skip { get; set; }
        [Description("Specify page size. Default is 50")]
        [InheritedProtoMember(201)] public int? PageSize { get; set; }
        [Description("Specify keys which objects to retrieve")]
        [InheritedProtoMember(202)] public Guid[] Keys { get; set; }

        public override BusinessObjectsResource<T> AuthorizedHandle()
        {
            var business = ApplicationData.Instance.Businesses.Get(Business);
            var output = business.OfType<T>();
            if (Keys != null && Keys.Length > 0)
            {
                var keys = Keys.ToHashSet();
                output = output.Where(x => keys.Contains(x.Key)).ToArray();
            }
            output = Filter(output);
            var totalRecords = output.Length;
            var page = output.Skip(Skip ?? 0).Take(PageSize ?? 50);
            var permissionNamespace = GetPermissionNamespace();
            var canCreate = permissionNamespace == null || UserPermissions.CanCreate(permissionNamespace);
            var canUpdate = permissionNamespace == null || UserPermissions.CanUpdate(permissionNamespace);
            var canDelete = permissionNamespace == null || UserPermissions.CanDelete(permissionNamespace);

            var items = page
                .Select(obj => new Item<T>(
                    Key: obj.Key,
                    Value: obj,
                    Links: new Dictionary<string, Link>
                    {
                        ["self"] = new Link(new TGet { Business = Business, Key = obj.Key }.ToUrl()),
                    },
                    Actions: ObjectActions(canUpdate, canDelete)))
                .ToArray();

            var links = Hyperlinks.ForCurrentDocument(this);
            var actions = new Dictionary<string, Link>();
            if (canCreate)
            {
                actions["create"] = Hyperlinks.ForAction<TPost>();
                if (business.Exists<T>()) links["defaults"] = new Link(new TGet { Business = Business, Key = Model.Object.GetGuidByType(typeof(T)) }.ToUrl());
            }

            return new BusinessObjectsResource<T>(Links: links, Actions: actions, Items: items, TotalRecords: totalRecords);
        }

        private static Dictionary<string, Link> ObjectActions(bool canUpdate, bool canDelete)
        {
            var actions = new Dictionary<string, Link>();
            if (canUpdate) actions["edit"] = Hyperlinks.ForAction<TPut>();
            if (canDelete) actions["delete"] = Hyperlinks.ForAction<TDelete>();
            return actions;
        }

        public virtual T[] Filter(T[] objects)
        {
            return objects;
        }
    }
}
