using System;
using System.Collections;
using System.Collections.Generic;
using UnityEngine;
using UnityEngine.Networking;

namespace Airy
{
    internal sealed class LiveConnection : MonoBehaviour
    {
        private LiveTracking tracking;
        private LivePanel panel;
        private IReadOnlyList<RoomAirQuality> rooms;
        private Coroutine session;
        private UnityWebRequest activeRequest;
        private string accessToken;
        private string refreshToken;
        private double refreshAt;
        private string challengeSession;
        private string challengeUsername;

        private sealed class Reply
        {
            public bool Success;
            public long Code;
            public string Body;
        }

        internal void Initialize(HouseGrid map, PurifierMotion motion, Shader routeShader, IReadOnlyList<RoomAirQuality> rooms)
        {
            this.rooms = rooms;
            tracking = new LiveTracking(map, motion, routeShader, rooms);
            panel = new LivePanel(transform, Submit, SignOut);
        }

        private void Submit(string email, string password)
        {
            if (session != null)
                return;

            bool changingPassword = challengeSession != null;
            if ((!changingPassword && string.IsNullOrWhiteSpace(email)) || string.IsNullOrEmpty(password))
            {
                panel.ShowMessage(changingPassword ? "Enter a new password." : "Enter your email and password.");
                return;
            }

            UnityWebRequest request = changingPassword
                ? LiveProtocol.Auth("RespondToAuthChallenge", new LiveProtocol.ChallengeBody
                {
                    Session = challengeSession,
                    ChallengeResponses = new LiveProtocol.ChallengeResponse
                    {
                        USERNAME = challengeUsername,
                        NEW_PASSWORD = password
                    }
                })
                : LiveProtocol.Auth("InitiateAuth", new LiveProtocol.LoginBody
                {
                    AuthParameters = new LiveProtocol.PasswordParameters
                    {
                        USERNAME = email.Trim(),
                        PASSWORD = password
                    }
                });
            panel.SetBusy();
            session = StartCoroutine(SignIn(request, email.Trim(), changingPassword));
        }

        private IEnumerator SignIn(UnityWebRequest request, string email, bool changingPassword)
        {
            var reply = new Reply();
            yield return Send(request, reply);
            var auth = DecodeAuth(reply.Body);
            if (reply.Success && auth != null && AcceptTokens(auth.AuthenticationResult))
            {
                ClearChallenge();
                panel.ShowConnection("Connecting...");
                yield return Poll();
            }
            else if (reply.Success && auth?.ChallengeName == "NEW_PASSWORD_REQUIRED" &&
                !string.IsNullOrEmpty(auth.Session) && IsEmptyAttributeList(auth.ChallengeParameters?.requiredAttributes))
            {
                challengeSession = auth.Session;
                challengeUsername = auth.ChallengeParameters?.USER_ID_FOR_SRP ?? email;
                panel.ShowLogin(true, "Set a new password to finish signing in.");
            }
            else
            {
                if (!changingPassword || IsAuthError(auth, "NotAuthorizedException"))
                    ClearChallenge();

                string message = "Sign-in failed. Try again.";
                if (reply.Code == 0 || reply.Code >= 500)
                    message = "Cognito is unreachable. Try again.";
                else if (IsAuthError(auth, "UserNotConfirmedException"))
                    message = "Verify your email in the mobile app, then sign in.";
                else if (IsAuthError(auth, "PasswordResetRequiredException"))
                    message = "Reset your password in the mobile app, then sign in.";
                else if (IsAuthError(auth, "NotAuthorizedException") || IsAuthError(auth, "UserNotFoundException"))
                    message = changingPassword ? "Sign in again to set a new password." : "Check your email and password.";
                else if (IsAuthError(auth, "InvalidPasswordException"))
                    message = "Choose a password that meets your account requirements.";
                else if (IsAuthError(auth, "TooManyRequestsException"))
                    message = "Too many sign-in attempts. Try again later.";
                else if (!string.IsNullOrEmpty(auth?.ChallengeName))
                    message = "This account requires another sign-in step. Complete it in the mobile app.";

                panel.ShowLogin(challengeSession != null, message);
            }

            session = null;
        }

        private static bool IsEmptyAttributeList(string raw) =>
            string.IsNullOrWhiteSpace(raw) || raw.Trim() == "[]";

        private bool AcceptTokens(LiveProtocol.Tokens tokens)
        {
            if (string.IsNullOrEmpty(tokens?.AccessToken) || tokens.ExpiresIn <= 0)
                return false;

            if (string.IsNullOrEmpty(tokens.RefreshToken) && string.IsNullOrEmpty(refreshToken))
                return false;

            accessToken = tokens.AccessToken;
            refreshToken = string.IsNullOrEmpty(tokens.RefreshToken) ? refreshToken : tokens.RefreshToken;
            refreshAt = Time.realtimeSinceStartupAsDouble + tokens.ExpiresIn - Math.Min(60, tokens.ExpiresIn / 2);
            return true;
        }

        private IEnumerator Poll()
        {
            bool mapChecked = false;
            bool forceRefresh = false;
            bool retriedUnauthorized = false;
            int retrySeconds = 1;

            while (true)
            {
                double started = Time.realtimeSinceStartupAsDouble;
                if (forceRefresh || started >= refreshAt)
                {
                    var refresh = new Reply();
                    yield return Send(LiveProtocol.Auth("GetTokensFromRefreshToken",
                        new LiveProtocol.RefreshBody { RefreshToken = refreshToken }), refresh);
                    var auth = DecodeAuth(refresh.Body);

                    if (!refresh.Success || !AcceptTokens(auth?.AuthenticationResult))
                    {
                        if (IsAuthError(auth, "NotAuthorizedException") || IsAuthError(auth, "RefreshTokenReuseException") ||
                            IsAuthError(auth, "UserNotFoundException") || refresh.Code == 401)
                        {
                            EndSession("Session expired. Sign in again.");
                            yield break;
                        }

                        tracking.Disconnect(false);
                        mapChecked = false;
                        forceRefresh = true;
                        yield return Retry("Could not refresh the session.", retrySeconds);
                        retrySeconds = NextRetry(retrySeconds);
                        continue;
                    }

                    forceRefresh = false;
                }

                var reply = new Reply();
                yield return Send(LiveProtocol.Read(mapChecked ? "/status" : "/map", accessToken), reply);
                if (reply.Code == 401)
                {
                    if (retriedUnauthorized)
                    {
                        EndSession("The server rejected this session. Sign in again.");
                        yield break;
                    }

                    forceRefresh = retriedUnauthorized = true;
                    continue;
                }

                if (reply.Code == 403)
                {
                    EndSession("Access to the simulation server was denied.");
                    yield break;
                }

                retriedUnauthorized = false;
                string error;
                if (!reply.Success)
                    error = reply.Code > 0 ? $"Server unavailable (HTTP {reply.Code})." : "Connection lost.";
                else if (!mapChecked)
                {
                    if (tracking.MatchesMap(reply.Body))
                    {
                        mapChecked = true;
                        continue;
                    }

                    error = "The server map differs from this scene.";
                }
                else
                {
                    var snapshot = LiveProtocol.Decode<LiveProtocol.Status>(reply.Body);
                    if (tracking.Apply(snapshot))
                    {
                        panel.ShowStatus(snapshot, tracking.DestinationName(snapshot.destination), rooms);
                        retrySeconds = 1;
                        float remaining = (float)(1 - (Time.realtimeSinceStartupAsDouble - started));
                        if (remaining > 0)
                            yield return new WaitForSecondsRealtime(remaining);
                        continue;
                    }

                    error = "The server sent an invalid position or route.";
                }

                tracking.Disconnect(false);
                mapChecked = false;
                yield return Retry(error, retrySeconds);
                retrySeconds = NextRetry(retrySeconds);
            }
        }

        private IEnumerator Retry(string reason, int seconds)
        {
            panel.ShowConnection($"{reason}\nReconnecting in {seconds}s...");
            yield return new WaitForSecondsRealtime(seconds);
        }

        private static int NextRetry(int seconds) => Math.Min(15, seconds * 2);

        private static LiveProtocol.AuthReply DecodeAuth(string json)
        {
            try { return JsonUtility.FromJson<LiveProtocol.AuthReply>(json); }
            catch (ArgumentException) { return null; }
        }

        private static bool IsAuthError(LiveProtocol.AuthReply reply, string name) =>
            reply?.__type == name || reply?.__type?.EndsWith("#" + name, StringComparison.Ordinal) == true;

        private IEnumerator Send(UnityWebRequest request, Reply reply)
        {
            activeRequest = request;
            using (request)
            {
                yield return request.SendWebRequest();
                reply.Success = request.result == UnityWebRequest.Result.Success;
                reply.Code = request.responseCode;
                reply.Body = request.downloadHandler.text;
                activeRequest = null;
            }
        }

        private void ClearChallenge()
        {
            challengeSession = null;
            challengeUsername = null;
        }

        private void SignOut()
        {
            CancelSession();
            EndSession("Signed out.");
        }

        private void EndSession(string message)
        {
            accessToken = refreshToken = null;
            ClearChallenge();
            tracking.Disconnect(true);
            panel.ShowLogin(false, message);
        }

        private void CancelSession()
        {
            UnityWebRequest request = activeRequest;
            activeRequest = null;
            if (request != null)
                request.Abort();
            if (session != null)
                StopCoroutine(session);
            session = null;
            request?.Dispose();
        }

        private void OnDestroy()
        {
            CancelSession();
            accessToken = refreshToken = null;
            ClearChallenge();
            tracking?.Dispose();
            panel?.Dispose();
        }
    }
}
