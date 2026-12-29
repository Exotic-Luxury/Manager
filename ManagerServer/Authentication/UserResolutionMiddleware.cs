using System;
using System.Net.Http.Headers;
using System.Text;
using System.Security.Claims;
using System.Threading.Tasks;
using ManagerServer;
using ManagerServer.Model;
using ManagerServer.Helpers;
using Microsoft.AspNetCore.Http;

namespace ManagerServer.Authentication
{
    public class UserResolutionMiddleware
    {
        private readonly RequestDelegate _next;

        public UserResolutionMiddleware(RequestDelegate next)
        {
            _next = next;
        }

        public async Task InvokeAsync(HttpContext context)
        {
            var user = await ResolveUserAsync(context);
            if (user != null)
            {
                context.SetManagerUser(user);
            }

            await _next(context);
        }

        private static async Task<UserRecord> ResolveUserAsync(HttpContext context)
        {
            if (Edition.IsDesktop)
            {
                return ApplicationData.Instance.Users.GetDesktopUser();
            }

            if (context.Request.Cookies["session"] != null)
            {
                var session = context.Request.Cookies["session"].ToString();
                if (!string.IsNullOrWhiteSpace(session))
                {
                    var userRecord = await ManagerServer.ApplicationData.Instance.Users.GetBySessionAsync(session);
                    if (userRecord != null)
                    {
                        return userRecord;
                    }                    
                }
            }

            if (!AuthenticationHeaderValue.TryParse(context.Request.Headers.Authorization, out var authorization)
                || !string.Equals(authorization.Scheme, "Basic", StringComparison.OrdinalIgnoreCase)
                || string.IsNullOrEmpty(authorization.Parameter))
            {
                return null;
            }

            string credentials;
            try
            {
                credentials = new UTF8Encoding(false, true).GetString(Convert.FromBase64String(authorization.Parameter));
            }
            catch (Exception ex) when (ex is FormatException or DecoderFallbackException)
            {
                return null;
            }

            var separator = credentials.IndexOf(':');
            if (separator <= 0 || separator == credentials.Length - 1) return null;
            var record = await ApplicationData.Instance.Users.GetByUsernameAsync(credentials[..separator]);
            return record?.Verify(credentials[(separator + 1)..], null) == true ? record : null;
        }
    }
}
