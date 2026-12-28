using System;
using System.Linq;
using System.Threading.Tasks;
using ManagerServer.Globalization;
using ManagerServer.Helpers;
using Microsoft.AspNetCore.Http;
using ProtoBuf;

namespace ManagerServer.HttpHandlers.Businesses.Business
{
    [ProtoContract]
    internal sealed class FormDelete : BusinessHandler
    {
        [ProtoMember(1)] public Guid Key;
        [ProtoMember(2)] public string Referrer;

        public override Task Post()
        {
            var deleteButton = true;
            /*
            var currentUser = this.GetCurrentUser();
            if (currentUser != null && currentUser.Type == UserType.Restricted)
            {
                var userPermissions = GetCurrentUserPermissions(FileID);
                if (userPermissions != null)
                {
                    if (userPermissions.PermittedActions == PermittedActions.View)
                    {
                        deleteButton = false;
                    }
                    else if (userPermissions.PermittedActions == PermittedActions.ViewCreate)
                    {
                        deleteButton = false;
                    }
                    else if (userPermissions.PermittedActions == PermittedActions.ViewCreateUpdate)
                    {
                        deleteButton = false;
                    }
                }
            }
            */

            if (!deleteButton)
            {
                Response.StatusCode = 409; // 409 Conflict
                return Response.WriteAsync("You don't have a permission to delete this object.");
            }

            var database = ApplicationData.Businesses.Get(Business);
            var periodError = AccountingPeriodValidation.GetError(database, database.SingleOrDefault(Key), null);
            if (periodError != null)
            {
                Response.StatusCode = 409;
                return Response.WriteAsync(periodError);
            }

            ApplicationData.Businesses.Process(Business, Key, GetUserName());

            Response.Headers["HX-Redirect"] = Referrer;

            return Task.CompletedTask;
        }
    }
}