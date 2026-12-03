using System;
using System.IO;
using System.Collections.Generic;
using System.Runtime.Serialization;
using System.Runtime.Serialization.Json;
using System.Text;
using UnityEngine;
using UnityEngine.Networking;

namespace Airy
{
    internal static class LiveProtocol
    {
        internal const string Server = "https://lg-air-purifier-demo.duckdns.org";
        internal const string ClientId = "j31cu1d9h0giauttffmoq8vqm";
        private const string Cognito = "https://cognito-idp.ap-southeast-2.amazonaws.com/";

        internal static UnityWebRequest Auth(string operation, object body)
        {
            var request = new UnityWebRequest(Cognito, UnityWebRequest.kHttpVerbPOST)
            {
                uploadHandler = new UploadHandlerRaw(Encoding.UTF8.GetBytes(JsonUtility.ToJson(body))),
                downloadHandler = new DownloadHandlerBuffer()
            };
            request.SetRequestHeader("Content-Type", "application/x-amz-json-1.1");
            request.SetRequestHeader("X-Amz-Target", "AWSCognitoIdentityProviderService." + operation);
            return Configure(request);
        }

        internal static UnityWebRequest Read(string path, string accessToken)
        {
            var request = UnityWebRequest.Get(Server + path);
            request.SetRequestHeader("Authorization", "Bearer " + accessToken);
            request.SetRequestHeader("Accept", "application/json");
            return Configure(request);
        }

        private static UnityWebRequest Configure(UnityWebRequest request)
        {
            request.timeout = 10;
            request.redirectLimit = 0;
            return request;
        }

        internal static T Decode<T>(string json) where T : class
        {
            try
            {
                using var data = new MemoryStream(Encoding.UTF8.GetBytes(json ?? ""));
                return new DataContractJsonSerializer(typeof(T), new DataContractJsonSerializerSettings { UseSimpleDictionaryFormat = true }).ReadObject(data) as T;
            }
            catch (Exception error) when (error is SerializationException || error is System.Xml.XmlException)
            {
                return null;
            }
        }

        [Serializable] internal sealed class LoginBody
        {
            public string AuthFlow = "USER_PASSWORD_AUTH";
            public string ClientId = LiveProtocol.ClientId;
            public PasswordParameters AuthParameters;
        }

        [Serializable] internal sealed class PasswordParameters
        {
            public string USERNAME;
            public string PASSWORD;
        }

        [Serializable] internal sealed class RefreshBody
        {
            public string ClientId = LiveProtocol.ClientId;
            public string RefreshToken;
        }

        [Serializable] internal sealed class ChallengeBody
        {
            public string ClientId = LiveProtocol.ClientId;
            public string ChallengeName = "NEW_PASSWORD_REQUIRED";
            public string Session;
            public ChallengeResponse ChallengeResponses;
        }

        [Serializable] internal sealed class ChallengeResponse
        {
            public string USERNAME;
            public string NEW_PASSWORD;
        }

        [Serializable] internal sealed class AuthReply
        {
            public Tokens AuthenticationResult;
            public string ChallengeName;
            public ChallengeDetails ChallengeParameters;
            public string Session;
            public string __type;
        }

        [Serializable] internal sealed class ChallengeDetails
        {
            public string USER_ID_FOR_SRP;
            public string requiredAttributes;
        }

        [Serializable] internal sealed class Tokens
        {
            public string AccessToken;
            public string RefreshToken;
            public int ExpiresIn;
        }

        [DataContract] internal sealed class Observation
        {
            [DataMember] public double? pm25;
        }

        [DataContract] internal sealed class Status
        {
            [DataMember(IsRequired = true)] public int[] position;
            [DataMember(IsRequired = true)] public int[][] remaining_path;
            [DataMember(IsRequired = true)] public int simulation_day;
            [DataMember(IsRequired = true)] public int simulation_time_seconds;
            [DataMember(IsRequired = true)] public int tick_seconds;
            [DataMember(IsRequired = true)] public bool is_running;
            [DataMember] public string room_name;
            [DataMember] public string status;
            [DataMember] public string mode;
            [DataMember] public string active_mode;
            [DataMember] public string destination;
            [DataMember] public bool is_measuring;
            [DataMember] public bool is_purifying;
            [DataMember] public bool finished;
            [DataMember] public Dictionary<string, Observation> observations;
        }
    }
}
