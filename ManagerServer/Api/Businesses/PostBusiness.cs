using System;
using ManagerServer.Authentication;
using ManagerServer.Endpoints;
using ManagerServer.Model;

namespace ManagerServer.Api.Businesses
{
    [ProtoContract]
    internal class PostBusiness : AuthenticatedEndpoint<bool>
    {
        public string Name { get; set; }

        public override bool AuthenticatedHandle()
        {
            if (!Edition.IsDesktop && Context.GetManagerUser().Type != UserType.Administrator)
                throw new ForbiddenException("Only administrators can create businesses.");
            GetApplicationData().Businesses.CreateAsync(Name).GetAwaiter().GetResult();
            return true;
        }
    }
}
