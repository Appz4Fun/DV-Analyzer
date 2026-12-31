using System.Globalization;
using System.Reflection;
using System.Text;
using System.Text.Json;
using BDInfoLib;
using BDInfoLib.BDROM;

namespace BDInfoCli;

internal sealed class Options
{
    public string? InputPath { get; set; }
    public string? Playlist { get; set; }
    public bool AllPlaylists { get; set; }
    public bool Quick { get; set; }
    public bool ShowVersion { get; set; }
    public bool ShowHelp { get; set; }
    public string? ReportOut { get; set; }
    public string? JsonOut { get; set; }
    public string? SanitizeName { get; set; }
    public string? DumpStream { get; set; }
    public string? DumpOut { get; set; }
    public long? DumpMaxBytes { get; set; }
}

internal static class Program
{
    private static int Main(string[] args)
    {
        CultureInfo.DefaultThreadCurrentCulture = CultureInfo.InvariantCulture;
        CultureInfo.DefaultThreadCurrentUICulture = CultureInfo.InvariantCulture;

        Options opts;
        try
        {
            opts = ParseArgs(args);
        }
        catch (Exception ex)
        {
            Console.Error.WriteLine($"Error: {ex.Message}");
            PrintUsage();
            return 2;
        }

        if (opts.ShowHelp || (args.Length == 0))
        {
            PrintUsage();
            return 0;
        }

        if (opts.ShowVersion)
        {
            Console.WriteLine($"BDInfo {GetVersionString()}");
            return 0;
        }

        if (string.IsNullOrWhiteSpace(opts.InputPath))
        {
            Console.Error.WriteLine("Error: input ISO or BDMV path is required.");
            return 2;
        }

        var fullInput = Path.GetFullPath(opts.InputPath);
        if (!File.Exists(fullInput) && !Directory.Exists(fullInput))
        {
            Console.Error.WriteLine($"Error: path not found: {fullInput}");
            return 1;
        }

        ConfigureSettings();

        var warnings = new List<string>();
        var fileErrors = new Dictionary<string, string>();
        using var bdrom = new BDROM(fullInput);

        bdrom.PlaylistFileScanError += (playlist, ex) =>
        {
            warnings.Add($"Playlist scan error ({playlist?.Name}): {ex.Message}");
            return true;
        };
        bdrom.StreamClipFileScanError += (clip, ex) =>
        {
            warnings.Add($"StreamClip scan error ({clip?.Name}): {ex.Message}");
            return true;
        };
        bdrom.StreamFileScanError += (stream, ex) =>
        {
            warnings.Add($"StreamFile scan error ({stream?.Name}): {ex.Message}");
            return true;
        };

        bdrom.Scan();

        if (!string.IsNullOrEmpty(opts.DumpStream))
        {
            return DumpStreamClip(bdrom, opts.DumpStream, opts.DumpOut, opts.DumpMaxBytes);
        }

        var allPlaylists = GetSortedPlaylists(bdrom);
        var selectedPlaylists = SelectPlaylists(bdrom, allPlaylists, opts);

        if (selectedPlaylists.Count == 0)
        {
            Console.Error.WriteLine("Error: no matching playlists found.");
            return 1;
        }

        if (!opts.Quick)
        {
            RunFullScan(selectedPlaylists, fileErrors);
        }

        var reportText = BuildReport(bdrom, selectedPlaylists, warnings, fileErrors);
        if (!string.IsNullOrEmpty(opts.ReportOut))
        {
            var dir = Path.GetDirectoryName(Path.GetFullPath(opts.ReportOut));
            if (!string.IsNullOrEmpty(dir)) Directory.CreateDirectory(dir);
            File.WriteAllText(opts.ReportOut, reportText, new UTF8Encoding(false));
        }
        else
        {
            Console.Write(reportText);
        }

        if (!string.IsNullOrEmpty(opts.JsonOut))
        {
            WriteJsonSummary(bdrom, allPlaylists, selectedPlaylists, warnings, fileErrors, opts);
        }

        return 0;
    }

    private static Options ParseArgs(string[] args)
    {
        var opts = new Options();
        for (var i = 0; i < args.Length; i++)
        {
            switch (args[i])
            {
                case "-h":
                case "--help":
                    opts.ShowHelp = true;
                    break;
                case "-v":
                case "--version":
                case "--Version":
                    opts.ShowVersion = true;
                    break;
                case "--all-playlists":
                    opts.AllPlaylists = true;
                    break;
                case "--quick":
                    opts.Quick = true;
                    break;
                case "--playlist":
                    opts.Playlist = RequireValue(args, ref i, "--playlist");
                    break;
                case "--out":
                    opts.ReportOut = RequireValue(args, ref i, "--out");
                    break;
                case "--json":
                    opts.JsonOut = RequireValue(args, ref i, "--json");
                    break;
                case "--sanitize-name":
                    opts.SanitizeName = RequireValue(args, ref i, "--sanitize-name");
                    break;
                case "--dump-stream":
                    opts.DumpStream = RequireValue(args, ref i, "--dump-stream");
                    break;
                case "--dump-out":
                    opts.DumpOut = RequireValue(args, ref i, "--dump-out");
                    break;
                case "--dump-max-bytes":
                    opts.DumpMaxBytes = long.Parse(RequireValue(args, ref i, "--dump-max-bytes"), CultureInfo.InvariantCulture);
                    break;
                default:
                    if (args[i].StartsWith('-'))
                        throw new ArgumentException($"Unknown option: {args[i]}");
                    if (opts.InputPath != null)
                        throw new ArgumentException($"Unexpected extra positional argument: {args[i]}");
                    opts.InputPath = args[i];
                    break;
            }
        }
        return opts;
    }

    private static string RequireValue(string[] args, ref int index, string flag)
    {
        if (index + 1 >= args.Length)
            throw new ArgumentException($"Missing value for {flag}");
        return args[++index];
    }

    private static void PrintUsage()
    {
        Console.WriteLine(
            "bdinfo-cli - Headless Blu-ray Disc / ISO analyzer powered by UniqProject BDInfoLib\n" +
            "Usage:\n" +
            "  bdinfo-cli <iso-or-bdmv-path> [options]\n\n" +
            "Options:\n" +
            "  --playlist <NNNNN.MPLS>   Scan specific playlist(s), comma-separated\n" +
            "  --all-playlists           Scan all valid playlists instead of only the main feature\n" +
            "  --quick                   Skip packet-level .m2ts scan (header metadata only)\n" +
            "  --out <file>              Write full BDInfo report text to <file>\n" +
            "  --json <file>             Write structured summary JSON to <file>\n" +
            "  --sanitize-name <name>    Label recorded in JSON summary instead of host path\n" +
            "  --dump-stream <file>      Extract a STREAM/*.m2ts file (e.g. 00000.M2TS) from ISO/BDMV\n" +
            "  --dump-out <file>         Output path for --dump-stream (defaults to stdout)\n" +
            "  --dump-max-bytes <bytes>  Optional byte cap when dumping a stream\n" +
            "  --version                 Print BDInfoLib version\n");
    }

    private static void ConfigureSettings()
    {
        BDInfoLibSettings.Load();
        BDInfoLibSettings.ExtendedStreamDiagnostics = true;
        BDInfoLibSettings.EnableSSIF = true;
        BDInfoLibSettings.FilterLoopingPlaylists = true;
        BDInfoLibSettings.FilterShortPlaylists = true;
        BDInfoLibSettings.FilterShortPlaylistsValue = 20;
        BDInfoLibSettings.KeepStreamOrder = true;
    }

    private static string GetVersionString()
    {
        var libVer = typeof(BDROM).Assembly.GetName().Version?.ToString()
            ?? Assembly.GetExecutingAssembly().GetName().Version?.ToString()
            ?? "0.8.0.1";
        return libVer;
    }

    private static int DumpStreamClip(BDROM bdrom, string streamName, string? outPath, long? maxBytes)
    {
        var key = streamName.ToUpperInvariant();
        if (!key.EndsWith(".M2TS", StringComparison.OrdinalIgnoreCase) &&
            !key.EndsWith(".SSIF", StringComparison.OrdinalIgnoreCase))
        {
            key += ".M2TS";
        }

        if (!bdrom.StreamFiles.TryGetValue(key, out var streamFile) || streamFile?.FileInfo == null)
        {
            Console.Error.WriteLine($"Error: stream file {key} not found on disc.");
            return 1;
        }

        using var src = streamFile.FileInfo.OpenRead();
        using var dst = string.IsNullOrEmpty(outPath)
            ? Console.OpenStandardOutput()
            : File.Create(outPath);

        var buf = new byte[1024 * 1024];
        long remaining = maxBytes ?? long.MaxValue;
        while (remaining > 0)
        {
            var toRead = (int)Math.Min(buf.Length, remaining);
            var n = src.Read(buf, 0, toRead);
            if (n <= 0) break;
            dst.Write(buf, 0, n);
            if (maxBytes.HasValue) remaining -= n;
        }
        dst.Flush();
        return 0;
    }

    private static List<TSPlaylistFile> GetSortedPlaylists(BDROM bdrom)
    {
        var list = bdrom.PlaylistFiles.Values
            .Where(p => p != null && p.IsInitialized)
            .ToList();

        list.Sort((x, y) =>
        {
            var validCmp = y.IsValid.CompareTo(x.IsValid);
            if (validCmp != 0) return validCmp;
            var lenCmp = y.TotalLength.CompareTo(x.TotalLength);
            if (lenCmp != 0) return lenCmp;
            return string.CompareOrdinal(x.Name, y.Name);
        });
        return list;
    }

    private static List<TSPlaylistFile> SelectPlaylists(BDROM bdrom, List<TSPlaylistFile> sorted, Options opts)
    {
        if (!string.IsNullOrWhiteSpace(opts.Playlist))
        {
            var selected = new List<TSPlaylistFile>();
            foreach (var raw in opts.Playlist.Split(',', StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries))
            {
                var name = raw.ToUpperInvariant();
                if (!name.EndsWith(".MPLS", StringComparison.OrdinalIgnoreCase))
                    name += ".MPLS";
                if (bdrom.PlaylistFiles.TryGetValue(name, out var pl) && pl != null)
                {
                    selected.Add(pl);
                }
                else
                {
                    Console.Error.WriteLine($"Warning: requested playlist {name} not found.");
                }
            }
            return selected;
        }

        if (opts.AllPlaylists)
        {
            var valid = sorted.Where(p => p.IsValid).ToList();
            return valid.Count > 0 ? valid : sorted;
        }

        var main = sorted.FirstOrDefault(p => p.IsValid && p.VideoStreams.Count > 0)
            ?? sorted.FirstOrDefault(p => p.IsValid)
            ?? sorted.FirstOrDefault();

        return main != null ? [main] : [];
    }

    private static void RunFullScan(List<TSPlaylistFile> targetPlaylists, Dictionary<string, string> fileErrors)
    {
        var targetSet = new HashSet<TSPlaylistFile>(targetPlaylists, ReferenceEqualityComparer.Instance);
        var streamFiles = new List<TSStreamFile>();
        var seenFiles = new HashSet<TSStreamFile>(ReferenceEqualityComparer.Instance);

        foreach (var playlist in targetPlaylists)
        {
            playlist.ClearBitrates(includeStreamFiles: false);
            playlist.ResetFullScanMetadata();
            foreach (var clip in playlist.StreamClips.Concat(playlist.GetActiveDependentStreamClips()))
            {
                if (clip?.StreamFile != null && seenFiles.Add(clip.StreamFile))
                {
                    streamFiles.Add(clip.StreamFile);
                }
            }
        }

        foreach (var streamFile in streamFiles)
        {
            foreach (var stream in streamFile.Streams.Values)
            {
                stream.PayloadBytes = 0;
                stream.PacketCount = 0;
                stream.PacketSeconds = 0;
            }
            streamFile.StreamDiagnostics.Clear();

            try
            {
                streamFile.AbortScan = false;
                var playlists = targetPlaylists
                    .Where(p => p.StreamClips.Any(c => c.Name == streamFile.Name) ||
                                p.HasActiveDependentStreamFile(streamFile.Name))
                    .ToList();
                streamFile.Scan(playlists, true);
            }
            catch (Exception ex)
            {
                fileErrors[streamFile.Name ?? "unknown"] = $"{ex.Message}\n{ex.StackTrace}";
            }
        }

        foreach (var playlist in targetPlaylists)
        {
            foreach (var clip in playlist.StreamClips)
            {
                if (clip?.StreamFile?.Streams.Values == null) continue;
                foreach (var stream in clip.StreamFile.Streams.Values.Where(s => s is { IsGraphicsStream: true }))
                {
                    if (!playlist.Streams.ContainsKey(stream.PID)) continue;
                    var plStream = (TSGraphicsStream)playlist.Streams[stream.PID];
                    var clipStream = (TSGraphicsStream)stream;
                    plStream.ForcedCaptions += clipStream.ForcedCaptions;
                    plStream.Captions += clipStream.Captions;
                    if (plStream.Width == 0 && clipStream.Width > 0) plStream.Width = clipStream.Width;
                    if (plStream.Height == 0 && clipStream.Height > 0) plStream.Height = clipStream.Height;
                }
            }
        }
    }

    private static string BuildReport(
        BDROM bdrom,
        List<TSPlaylistFile> playlists,
        List<string> warnings,
        Dictionary<string, string> fileErrors)
    {
        var sb = new StringBuilder(Math.Max(64 * 1024, playlists.Count * 128 * 1024));
        var summary = new StringBuilder(2048);

        var protection = bdrom.IsBDPlus ? "BD+" : bdrom.IsUHD ? "AACS2" : "AACS";

        if (!string.IsNullOrEmpty(bdrom.DiscTitle))
            sb.Append($"{"Disc Title:",-16}{bdrom.DiscTitle}\r\n");

        sb.Append($"{"Disc Label:",-16}{bdrom.VolumeLabel}\r\n");
        sb.Append($"{"Disc Size:",-16}{bdrom.Size:N0} bytes\r\n");
        sb.Append($"{"Protection:",-16}{protection}\r\n");

        var extraFeatures = new List<string>();
        if (bdrom.IsUHD) extraFeatures.Add("Ultra HD");
        if (bdrom.IsBDJava) extraFeatures.Add("BD-Java");
        if (bdrom.Is50Hz) extraFeatures.Add("50Hz Content");
        if (bdrom.Is3D) extraFeatures.Add("Blu-ray 3D");
        if (bdrom.IsDBOX) extraFeatures.Add("D-BOX Motion Code");
        if (bdrom.IsPSP) extraFeatures.Add("PSP Digital Copy");

        var extraFeaturesText = extraFeatures.Count > 0 ? string.Join(", ", extraFeatures) : string.Empty;
        if (extraFeatures.Count > 0)
            sb.Append($"{"Extras:",-16}{extraFeaturesText}\r\n");

        var appVersion = GetVersionString();
        sb.Append($"{"BDInfo:",-16}{appVersion}\r\n");
        sb.Append("\r\n");
        sb.Append($"{"Notes:",-16}\r\n");
        sb.Append(
            "\r\n" +
            "BDINFO HOME:\r\n" +
            "  Cinema Squid (old)\r\n" +
            "    http://www.cinemasquid.com/blu-ray/tools/bdinfo\r\n" +
            "  UniqProject GitHub (new)\r\n" +
            "    https://github.com/UniqProject/BDInfo\r\n\r\n" +
            "INCLUDES FORUMS REPORT FOR:\r\n" +
            "  AVS Forum Blu-ray Audio and Video Specifications Thread\r\n" +
            "    http://www.avsforum.com/avs-vb/showthread.php?t=1155731\r\n" +
            "\r\n");

        foreach (var w in warnings)
        {
            sb.Append($"WARNING: {w}\r\n");
        }
        if (fileErrors.Count > 0)
        {
            sb.Append("WARNING: File errors were encountered during scan:\r\n");
            foreach (var (fileName, errText) in fileErrors)
            {
                sb.Append($"\r\n{fileName}\t{errText}\r\n");
            }
        }

        var discSize = $"{bdrom.Size:N0}";
        Queue<double> window1Bits = new();
        Queue<double> window1Seconds = new();
        Queue<double> window5Bits = new();
        Queue<double> window5Seconds = new();
        Queue<double> window10Bits = new();
        Queue<double> window10Seconds = new();
        HashSet<string> reportedClips = new();

        foreach (var playlist in playlists)
        {
            summary.Clear();
            var title = playlist.Name;
            var playlistTotalLength = new TimeSpan((long)(playlist.TotalLength * 10000000));
            var totalLength = $"{playlistTotalLength:hh\\:mm\\:ss\\.fff}";
            var totalLengthShort = $"{playlistTotalLength:hh\\:mm\\:ss}";
            var totalSize = $"{playlist.TotalSize:N0}";
            var totalBitrate = $"{Math.Round((double)playlist.TotalBitRate / 10000) / 100:F2}";

            var playlistAngleLength = new TimeSpan((long)(playlist.TotalAngleLength * 10000000));
            var totalAngleLength = $"{playlistAngleLength:hh\\:mm\\:ss\\.fff}";
            var totalAngleSize = $"{playlist.TotalAngleSize:N0}";
            var totalAngleBitrate = $"{Math.Round((double)playlist.TotalAngleBitRate / 10000) / 100:F2}";

            List<string> angleLengths = new();
            List<string> angleSizes = new();
            List<string> angleBitrates = new();
            List<string> angleTotalLengths = new();
            List<string> angleTotalSizes = new();
            List<string> angleTotalBitrates = new();
            if (playlist.AngleCount > 0)
            {
                for (var angleIndex = 0; angleIndex < playlist.AngleCount; angleIndex++)
                {
                    double angleLength = 0;
                    ulong angleSize = 0;
                    ulong angleTotalSize = 0;
                    if (angleIndex < playlist.AngleClips.Count && playlist.AngleClips[angleIndex] != null)
                    {
                        foreach (var clip in playlist.AngleClips[angleIndex].Values)
                        {
                            angleTotalSize += clip.PacketSize;
                            if (clip.AngleIndex != angleIndex + 1) continue;
                            angleSize += clip.PacketSize;
                            angleLength += clip.Length;
                        }
                    }

                    angleSizes.Add($"{angleSize:N0}");
                    var angleTimeSpan = new TimeSpan((long)(angleLength * 10000000));
                    angleLengths.Add($"{angleTimeSpan:hh\\:mm\\:ss\\.fff}");
                    angleTotalSizes.Add($"{angleTotalSize:N0}");
                    angleTotalLengths.Add(totalLength);

                    double angleBitrate = angleLength > 0 ? Math.Round((angleSize * 8D) / angleLength / 10000) / 100 : 0;
                    angleBitrates.Add($"{angleBitrate:F2} kbps");

                    double angleTotalBitrate = playlist.TotalLength > 0
                        ? Math.Round((angleTotalSize * 8D) / playlist.TotalLength / 10000) / 100
                        : 0;
                    angleTotalBitrates.Add($"{angleTotalBitrate:F2} kbps");
                }
            }

            var videoCodec = "";
            var videoBitrate = "";
            if (playlist.VideoStreams.Count > 0)
            {
                TSStream videoStream = playlist.VideoStreams[0];
                videoCodec = videoStream.CodecAltName;
                videoBitrate = $"{Math.Round((double)videoStream.BitRate / 10000) / 100:F2}";
            }

            var audio1 = "";
            var languageCode1 = "";
            if (playlist.AudioStreams.Count > 0)
            {
                var audioStream = playlist.AudioStreams[0];
                languageCode1 = audioStream.LanguageCode;
                audio1 = FormatQuickAudio(audioStream);
            }

            var audio2 = "";
            if (playlist.AudioStreams.Count > 1)
            {
                for (var i = 1; i < playlist.AudioStreams.Count; i++)
                {
                    var audioStream = playlist.AudioStreams[i];
                    if (audioStream.LanguageCode == languageCode1 &&
                        audioStream.StreamType != TSStreamType.AC3_PLUS_SECONDARY_AUDIO &&
                        audioStream.StreamType != TSStreamType.DTS_HD_SECONDARY_AUDIO &&
                        !(audioStream.StreamType == TSStreamType.AC3_AUDIO && audioStream.ChannelCount == 2))
                    {
                        audio2 = FormatQuickAudio(audioStream);
                        break;
                    }
                }
            }

            sb.Append("\r\n\"********************\\\r\n");
            sb.Append($"PLAYLIST: {playlist.Name}\r\n");
            sb.Append("\"********************\\\r\n\r\n<--- BEGIN FORUMS PASTE --->\r\n[code]\r\n");
            sb.Append($"{" ",-64}{" ",-8}{" ",-10}{" ",-18}{" ",-18}{"Total",-13}{"Video",-13}{" ",-42}{" ",-25}\r\n");
            sb.Append($"{"Title",-64}{"Codec",-8}{"Length",-10}{"Movie Size",-18}{"Disc Size",-18}{"Bitrate",-13}{"Bitrate",-13}{"Main Audio Track",-42}{"Secondary Audio Track",-25}\r\n");
            sb.Append($"{"-----",-64}{"------",-8}{"-------",-10}{"--------------",-18}{"----------------",-18}{"-----------",-13}{"-----------",-13}{"------------------",-42}{"---------------------",-25}\r\n");
            sb.Append($"{title,-64}{videoCodec,-8}{totalLengthShort,-10}{totalSize,-18}{discSize,-18}{totalBitrate + " Mbps",-13}{videoBitrate + " Mbps",-13}{audio1,-42}{audio2,-25}\r\n");
            sb.Append("[/code]\r\n\r\n[code]\r\nDISC INFO:\r\n");

            if (!string.IsNullOrEmpty(bdrom.DiscTitle))
                sb.Append($"{"Disc Title:",-16}{bdrom.DiscTitle}\r\n");

            sb.Append($"{"Disc Label:",-16}{bdrom.VolumeLabel}\r\n");
            sb.Append($"{"Disc Size:",-16}{discSize} bytes\r\n");
            sb.Append($"{"Protection:",-16}{protection}\r\n");
            if (extraFeatures.Count > 0)
                sb.Append($"{"Extras:",-16}{extraFeaturesText}\r\n");
            sb.Append($"{"BDInfo:",-16}{appVersion}\r\n");

            sb.Append("\r\nPLAYLIST REPORT:\r\n\r\n");
            sb.Append($"{"Name:",-16}{title}\r\n");
            sb.Append($"{"Length:",-16}{totalLength} (h:m:s.ms)\r\n");
            sb.Append($"{"Size:",-16}{totalSize} bytes\r\n");
            sb.Append($"{"Total Bitrate:",-16}{totalBitrate} Mbps\r\n");

            if (playlist.AngleCount > 0)
            {
                for (var angleIndex = 0; angleIndex < playlist.AngleCount; angleIndex++)
                {
                    sb.Append($"{$"Angle {angleIndex + 1} Length:",-24}{angleLengths[angleIndex]} (h:mm:ss.ms) / {angleTotalLengths[angleIndex]} (h:mm:ss.ms)\r\n");
                    sb.Append($"{$"Angle {angleIndex + 1} Size:",-24}{angleSizes[angleIndex]} bytes / {angleTotalSizes[angleIndex]} bytes\r\n");
                    sb.Append($"{$"Angle {angleIndex + 1} Total Bitrate:",-24}{angleBitrates[angleIndex]} Mbps / {angleTotalBitrates[angleIndex]} Mbps");
                }
                sb.Append("\r\n");
                sb.Append($"{"All Angles Length:",-24}{totalAngleLength} (h:m:s.ms)\r\n");
                sb.Append($"{"All Angles Size:",-24}{totalAngleSize} bytes\r\n");
                sb.Append($"{"All Angles Bitrate:",-24}{totalAngleBitrate} Mbps\r\n");
            }

            if (!string.IsNullOrEmpty(bdrom.DiscTitle))
                summary.Append($"{"Disc Title:",-16}{bdrom.DiscTitle}\r\n");
            summary.Append($"{"Disc Label:",-16}{bdrom.VolumeLabel}\r\n");
            summary.Append($"{"Disc Size:",-16}{discSize} bytes\r\n");
            summary.Append($"{"Protection:",-16}{protection}\r\n");
            summary.Append($"{"Playlist:",-16}{title}\r\n");
            summary.Append($"{"Size:",-16}{totalSize} bytes\r\n");
            summary.Append($"{"Length:",-16}{totalLength}\r\n");
            summary.Append($"{"Total Bitrate:",-16}{totalBitrate} Mbps\r\n");

            if (playlist.HasHiddenTracks)
                sb.Append("\r\n(*) Indicates included stream hidden by this playlist.\r\n");

            AppendVideoSection(sb, summary, playlist);
            AppendAudioSection(sb, summary, playlist);
            AppendGraphicsSection(sb, summary, playlist);
            AppendTextSection(sb, playlist);
            AppendFilesSection(sb, playlist);
            AppendChaptersSection(
                sb, playlist,
                window1Bits, window1Seconds,
                window5Bits, window5Seconds,
                window10Bits, window10Seconds);
            AppendStreamDiagnostics(sb, playlist, reportedClips);

            sb.Append("\r\n[/code]\r\n<---- END FORUMS PASTE ---->\r\n\r\n");
            sb.Append("QUICK SUMMARY:\r\n\r\n");
            sb.Append(summary);
            sb.Append("\r\n");
        }

        return sb.ToString();
    }

    private static string FormatQuickAudio(TSAudioStream audioStream)
    {
        var text = $"{audioStream.CodecAltName} {audioStream.ChannelDescription}";
        if (audioStream.BitRate > 0)
            text += $" {(int)Math.Round((double)audioStream.BitRate / 1000)} kbps";
        if (audioStream.SampleRate > 0 && audioStream.BitDepth > 0)
            text += $" ({(int)Math.Round((double)audioStream.SampleRate / 1000)}kHz/{audioStream.BitDepth}-bit)";
        return text;
    }

    private static void AppendVideoSection(StringBuilder sb, StringBuilder summary, TSPlaylistFile playlist)
    {
        if (playlist.VideoStreams.Count <= 0) return;

        sb.Append("\r\nVIDEO:\r\n\r\n");
        sb.Append($"{"Codec",-24}{"Bitrate",-20}{"Description",-16}\r\n");
        sb.Append($"{"---------------",-24}{"-------------",-20}{"-----------",-16}\r\n");

        TSVideoStream primaryVideoStream = null;
        long totalHevcBitRate = 0;
        foreach (var videoStream in playlist.VideoStreams)
        {
            if (videoStream.AngleIndex == 0 &&
                videoStream.StreamType == TSStreamType.HEVC_VIDEO &&
                videoStream.BitRate > 0)
            {
                totalHevcBitRate += videoStream.BitRate;
            }

            if (primaryVideoStream == null &&
                videoStream.StreamType != TSStreamType.MVC_VIDEO &&
                !TSCodecHEVC.IsDolbyVisionStream(videoStream))
            {
                primaryVideoStream = videoStream;
            }
        }
        primaryVideoStream ??= playlist.VideoStreams[0];

        foreach (var stream in playlist.SortedStreams)
        {
            if (!stream.IsVideoStream) continue;

            var streamName = stream.CodecName;
            if (stream.AngleIndex > 0) streamName += $" ({stream.AngleIndex})";

            var streamBitrate = $"{(int)Math.Round((double)stream.BitRate / 1000):D}";
            if (stream.AngleIndex > 0)
                streamBitrate += $" ({(int)Math.Round((double)stream.ActiveBitRate / 1000):D})";
            streamBitrate += " kbps";

            if (stream.AngleIndex == 0 &&
                !ReferenceEquals(stream, primaryVideoStream) &&
                stream.BitRate > 0 &&
                totalHevcBitRate > stream.BitRate &&
                TSCodecHEVC.IsDolbyVisionStream(stream))
            {
                var dvPercentage = (double)stream.BitRate / totalHevcBitRate * 100.0;
                streamBitrate += FormattableString.Invariant($" ({dvPercentage:F2}%)");
            }

            var bitrateColumn = streamBitrate.Length >= 20 ? streamBitrate + " " : $"{streamBitrate,-20}";
            var prefix = stream.IsHidden ? "* " : "";
            sb.Append($"{prefix + streamName,-24}{bitrateColumn}{stream.Description,-16}\r\n");
            summary.Append($"{prefix + "Video:",-16}{streamName} / {streamBitrate} / {stream.Description}\r\n");
        }
    }

    private static void AppendAudioSection(StringBuilder sb, StringBuilder summary, TSPlaylistFile playlist)
    {
        if (playlist.AudioStreams.Count <= 0) return;

        sb.Append("\r\nAUDIO:\r\n\r\n");
        sb.Append($"{"Codec",-32}{"Language",-16}{"Bitrate",-16}{"Description",-16}\r\n");
        sb.Append($"{"---------------",-32}{"-------------",-16}{"-------------",-16}{"-----------",-16}\r\n");

        foreach (var stream in playlist.SortedStreams)
        {
            if (!stream.IsAudioStream) continue;
            var streamBitrate = $"{(int)Math.Round((double)stream.BitRate / 1000),5:D} kbps";
            var prefix = stream.IsHidden ? "* " : "";
            sb.Append($"{prefix + stream.CodecName,-32}{stream.LanguageName,-16}{streamBitrate,-16}{stream.Description,-16}\r\n");
            summary.Append($"{prefix + "Audio:",-16}{stream.LanguageName} / {stream.CodecName} / {stream.Description}\r\n");
        }
    }

    private static void AppendGraphicsSection(StringBuilder sb, StringBuilder summary, TSPlaylistFile playlist)
    {
        if (playlist.GraphicsStreams.Count <= 0) return;

        sb.Append("\r\nSUBTITLES:\r\n\r\n");
        sb.Append($"{"Codec",-32}{"Language",-16}{"Bitrate",-16}{"Description",-16}\r\n");
        sb.Append($"{"---------------",-32}{"-------------",-16}{"-------------",-16}{"-----------",-16}\r\n");

        foreach (var stream in playlist.SortedStreams)
        {
            if (!stream.IsGraphicsStream) continue;
            var streamBitrate = $"{(double)stream.BitRate / 1000,5:F2} kbps";
            var prefix = stream.IsHidden ? "* " : "";
            sb.Append($"{prefix + stream.CodecName,-32}{stream.LanguageName,-16}{streamBitrate,-16}{stream.Description,-16}\r\n");
            summary.Append($"{prefix + "Subtitle:",-16}{stream.LanguageName} / {streamBitrate.Trim()}\r\n");
        }
    }

    private static void AppendTextSection(StringBuilder sb, TSPlaylistFile playlist)
    {
        if (playlist.TextStreams.Count <= 0) return;

        sb.Append("\r\nTEXT:\r\n\r\n");
        sb.Append($"{"Codec",-32}{"Language",-16}{"Bitrate",-16}{"Description",-16}\r\n");
        sb.Append($"{"---------------",-32}{"-------------",-16}{"-------------",-16}{"-----------",-16}\r\n");

        foreach (var stream in playlist.SortedStreams)
        {
            if (!stream.IsTextStream) continue;
            var streamBitrate = $"{(double)stream.BitRate / 1000,5:F2} kbps";
            var prefix = stream.IsHidden ? "* " : "";
            sb.Append($"{prefix + stream.CodecName,-32}{stream.LanguageName,-16}{streamBitrate,-16}{stream.Description,-16}\r\n");
        }
    }

    private static void AppendFilesSection(StringBuilder sb, TSPlaylistFile playlist)
    {
        sb.Append("\r\nFILES:\r\n\r\n");
        sb.Append($"{"Name",-16}{"Time In",-16}{"Length",-16}{"Size",-16}{"Total Bitrate",-16}\r\n");
        sb.Append($"{"---------------",-16}{"-------------",-16}{"-------------",-16}{"-------------",-16}{"-------------",-16}\r\n");

        foreach (var clip in playlist.GetFileDisplayStreamClips())
        {
            var clipName = clip.DisplayName;
            var effectiveAngleIndex = clip.IsDependentViewClip
                ? clip.PairedMainClip?.AngleIndex ?? 0
                : clip.AngleIndex;
            if (effectiveAngleIndex > 0) clipName += $" ({effectiveAngleIndex})";

            var clipSize = $"{clip.PacketSize:N0}";
            var clipInSpan = new TimeSpan((long)(clip.RelativeTimeIn * 10000000));
            var clipLengthSpan = new TimeSpan((long)(clip.Length * 10000000));
            var clipTimeIn = $"{clipInSpan:h\\:mm\\:ss\\.fff}";
            var clipLength = $"{clipLengthSpan:h\\:mm\\:ss\\.fff}";
            var clipBitrate = $"{Math.Round((double)clip.PacketBitRate / 1000),6:N0} kbps";

            sb.Append($"{clipName,-16}{clipTimeIn,-16}{clipLength,-16}{clipSize,-16}{clipBitrate,-16}\r\n");
        }
    }

    private static void AppendChaptersSection(
        StringBuilder sb,
        TSPlaylistFile playlist,
        Queue<double> window1Bits,
        Queue<double> window1Seconds,
        Queue<double> window5Bits,
        Queue<double> window5Seconds,
        Queue<double> window10Bits,
        Queue<double> window10Seconds)
    {
        sb.Append("\r\nCHAPTERS:\r\n\r\n");
        sb.Append($"{"Number",-16}{"Time In",-16}{"Length",-16}{"Avg Video Rate",-16}{"Max 1-Sec Rate",-16}{"Max 1-Sec Time",-16}{"Max 5-Sec Rate",-16}");
        sb.Append($"{"Max 5-Sec Time",-16}{"Max 10Sec Rate",-16}{"Max 10Sec Time",-16}{"Avg Frame Size",-16}{"Max Frame Size",-16}{"Max Frame Time",-16}\r\n");
        sb.Append($"{"------",-16}{"-------------",-16}{"-------------",-16}{"--------------",-16}{"--------------",-16}{"--------------",-16}{"--------------",-16}");
        sb.Append($"{"--------------",-16}{"--------------",-16}{"--------------",-16}{"--------------",-16}{"--------------",-16}{"--------------",-16}\r\n");

        window1Bits.Clear();
        window1Seconds.Clear();
        var window1BitsSum = 0D;
        var window1SecondsSum = 0D;
        var window1PeakBitrate = 0D;
        var window1PeakLocation = 0D;

        window5Bits.Clear();
        window5Seconds.Clear();
        var window5BitsSum = 0D;
        var window5SecondsSum = 0D;
        var window5PeakBitrate = 0D;
        var window5PeakLocation = 0D;

        window10Bits.Clear();
        window10Seconds.Clear();
        var window10BitsSum = 0D;
        var window10SecondsSum = 0D;
        var window10PeakBitrate = 0D;
        var window10PeakLocation = 0D;

        var chapterPosition = 0D;
        var chapterBits = 0D;
        var chapterFrameCount = 0L;
        var chapterMaxFrameSize = 0D;
        var chapterMaxFrameLocation = 0D;

        var diagPID = playlist.VideoStreams.Count > 0 ? playlist.VideoStreams[0].PID : (ushort)0;
        var chapterIndex = 0;
        var clipIndex = 0;
        var diagIndex = 0;

        while (chapterIndex < playlist.Chapters.Count)
        {
            TSStreamClip clip = clipIndex < playlist.StreamClips.Count ? playlist.StreamClips[clipIndex] : null;
            var chapterStart = playlist.Chapters[chapterIndex];
            var chapterEnd = chapterIndex < playlist.Chapters.Count - 1
                ? playlist.Chapters[chapterIndex + 1]
                : playlist.TotalLength;
            var chapterLength = chapterEnd - chapterStart;

            List<TSStreamDiagnostics> diagList = null;
            if (clip is { AngleIndex: 0 } &&
                TSPlaylistFile.TryResolveClipDiagnostics(clip, diagPID, out var diagClip, out diagList))
            {
                while (diagIndex < diagList.Count && chapterPosition < chapterEnd)
                {
                    var diag = diagList[diagIndex++];
                    if (diagClip.HasTimeRange && !diagClip.ContainsTimestamp(diag.Marker)) continue;

                    chapterPosition = diagClip.MapToPlaylistTime(diag.Marker);
                    var seconds = diag.Interval;
                    var bits = diag.Bytes * 8.0;

                    chapterBits += bits;
                    if (diag.Tag != null) chapterFrameCount++;

                    window1SecondsSum += seconds;
                    window1Seconds.Enqueue(seconds);
                    window1BitsSum += bits;
                    window1Bits.Enqueue(bits);

                    window5SecondsSum += seconds;
                    window5Seconds.Enqueue(seconds);
                    window5BitsSum += bits;
                    window5Bits.Enqueue(bits);

                    window10SecondsSum += seconds;
                    window10Seconds.Enqueue(seconds);
                    window10BitsSum += bits;
                    window10Bits.Enqueue(bits);

                    if (bits > chapterMaxFrameSize * 8)
                    {
                        chapterMaxFrameSize = bits / 8;
                        chapterMaxFrameLocation = chapterPosition;
                    }
                    if (window1SecondsSum > 1.0)
                    {
                        var bitrate = window1BitsSum / window1SecondsSum;
                        if (bitrate > window1PeakBitrate && chapterPosition - window1SecondsSum > 0)
                        {
                            window1PeakBitrate = bitrate;
                            window1PeakLocation = chapterPosition - window1SecondsSum;
                        }
                        window1BitsSum -= window1Bits.Dequeue();
                        window1SecondsSum -= window1Seconds.Dequeue();
                    }
                    if (window5SecondsSum > 5.0)
                    {
                        var bitrate = window5BitsSum / window5SecondsSum;
                        if (bitrate > window5PeakBitrate && chapterPosition - window5SecondsSum > 0)
                        {
                            window5PeakBitrate = bitrate;
                            window5PeakLocation = Math.Max(0, chapterPosition - window5SecondsSum);
                        }
                        window5BitsSum -= window5Bits.Dequeue();
                        window5SecondsSum -= window5Seconds.Dequeue();
                    }
                    if (window10SecondsSum > 10.0)
                    {
                        var bitrate = window10BitsSum / window10SecondsSum;
                        if (bitrate > window10PeakBitrate && chapterPosition - window10SecondsSum > 0)
                        {
                            window10PeakBitrate = bitrate;
                            window10PeakLocation = chapterPosition - window10SecondsSum;
                        }
                        window10BitsSum -= window10Bits.Dequeue();
                        window10SecondsSum -= window10Seconds.Dequeue();
                    }
                }
            }

            if (diagList == null || diagIndex == diagList.Count)
            {
                if (clipIndex < playlist.StreamClips.Count)
                {
                    clipIndex++;
                    diagIndex = 0;
                }
                else
                {
                    chapterPosition = chapterEnd;
                }
            }

            if (chapterPosition >= chapterEnd)
            {
                ++chapterIndex;
                var window1PeakSpan = new TimeSpan((long)(window1PeakLocation * 10000000));
                var window5PeakSpan = new TimeSpan((long)(window5PeakLocation * 10000000));
                var window10PeakSpan = new TimeSpan((long)(window10PeakLocation * 10000000));
                var chapterMaxFrameSpan = new TimeSpan((long)(chapterMaxFrameLocation * 10000000));
                var chapterStartSpan = new TimeSpan((long)(chapterStart * 10000000));
                var chapterLengthSpan = new TimeSpan((long)(chapterLength * 10000000));

                double chapterBitrate = chapterLength > 0 ? chapterBits / chapterLength : 0;
                double chapterAvgFrameSize = chapterFrameCount > 0 ? chapterBits / chapterFrameCount / 8 : 0;

                sb.Append($"{chapterIndex,-16}{$"{chapterStartSpan:h\\:mm\\:ss\\.fff}",-16}{$"{chapterLengthSpan:h\\:mm\\:ss\\.fff}",-16}{$"{Math.Round(chapterBitrate / 1000),6:N0} kbps",-16}");
                sb.Append($"{$"{Math.Round(window1PeakBitrate / 1000),6:N0} kbps",-16}{$"{window1PeakSpan:hh\\:mm\\:ss\\.fff}",-16}{$"{Math.Round(window5PeakBitrate / 1000),6:N0} kbps",-16}");
                sb.Append($"{$"{window5PeakSpan:hh\\:mm\\:ss\\.fff}",-16}{$"{Math.Round(window10PeakBitrate / 1000),6:N0} kbps",-16}{$"{window10PeakSpan:hh\\:mm\\:ss\\.fff}",-16}");
                sb.Append($"{$"{chapterAvgFrameSize,7:N0} bytes",-16}{$"{chapterMaxFrameSize,7:N0} bytes",-16}{$"{chapterMaxFrameSpan:hh\\:mm\\:ss\\.fff}",-16}\r\n");

                window1Bits.Clear();
                window1Seconds.Clear();
                window1BitsSum = 0;
                window1SecondsSum = 0;
                window1PeakBitrate = 0;
                window1PeakLocation = 0;

                window5Bits.Clear();
                window5Seconds.Clear();
                window5BitsSum = 0;
                window5SecondsSum = 0;
                window5PeakBitrate = 0;
                window5PeakLocation = 0;

                window10Bits.Clear();
                window10Seconds.Clear();
                window10BitsSum = 0;
                window10SecondsSum = 0;
                window10PeakBitrate = 0;
                window10PeakLocation = 0;

                chapterBits = 0;
                chapterFrameCount = 0;
                chapterMaxFrameSize = 0;
                chapterMaxFrameLocation = 0;
            }
        }
    }

    private static void AppendStreamDiagnostics(
        StringBuilder sb,
        TSPlaylistFile playlist,
        HashSet<string> reportedClips)
    {
        sb.Append("\r\nSTREAM DIAGNOSTICS:\r\n\r\n");
        sb.Append($"{"File",-16}{"PID",-16}{"Type",-16}{"Codec",-16}{"Language",-24}{"Seconds",-24}{$"{"Bitrate",11}",-24}{$"{"Bytes",10}",-16}{$"{"Packets",9}",-16}\r\n");
        sb.Append($"{"----------",-16}{"-------------",-16}{"-----",-16}{"----------",-16}{"-------------",-24}{"--------------",-24}{"---------------",-24}{"--------------",-16}{"-----------",-16}\r\n");

        reportedClips.Clear();
        foreach (var clip in playlist.StreamClips.Concat(playlist.GetActiveDependentStreamClips()))
        {
            if (clip.StreamFile == null || !reportedClips.Add(clip.Name))
                continue;

            var clipName = clip.DisplayName;
            if (clip.AngleIndex > 0) clipName += $" ({clip.AngleIndex})";

            var fileLength = clip.StreamFile.Length;
            var clipSeconds = fileLength > 0 ? fileLength.ToString("F3") : "0";

            foreach (var clipStream in clip.StreamFile.Streams.Values)
            {
                if (!playlist.Streams.TryGetValue(clipStream.PID, out var playlistStream))
                    continue;

                var clipBitRate = fileLength > 0
                    ? $"{Math.Round((double)clipStream.PayloadBytes * 8 / fileLength / 1000),7:N0} kbps"
                    : $"{0,7:N0} kbps";

                var language = !string.IsNullOrEmpty(playlistStream.LanguageCode)
                    ? $"{playlistStream.LanguageCode} ({playlistStream.LanguageName})"
                    : "";

                sb.Append($"{clipName,-16}{$"{clipStream.PID} (0x{clipStream.PID:X})",-16}{$"0x{(byte)clipStream.StreamType:X2}",-16}{clipStream.CodecShortName,-16}{language,-24}{clipSeconds,-24}");
                sb.Append($"{clipBitRate,-24}{$"{clipStream.PayloadBytes,14:N0}",-16}{$"{clipStream.PacketCount,11:N0}",-16}\r\n");
            }
        }
    }

    private static void WriteJsonSummary(
        BDROM bdrom,
        List<TSPlaylistFile> allPlaylists,
        List<TSPlaylistFile> selectedPlaylists,
        List<string> warnings,
        Dictionary<string, string> fileErrors,
        Options opts)
    {
        var primary = selectedPlaylists[0];
        var mainClips = primary.GetFileDisplayStreamClips()
            .Select(c => new
            {
                name = c.DisplayName,
                stream_file = c.Name,
                length_seconds = Math.Round(c.Length, 3),
                packet_size = c.PacketSize,
                is_dependent_view = c.IsDependentViewClip,
            })
            .ToList();

        var videoTracks = primary.SortedStreams
            .Where(s => s.IsVideoStream)
            .Select(s => new
            {
                pid = $"0x{s.PID:X4}",
                codec = s.CodecName,
                bitrate_bps = s.BitRate,
                bitrate_kbps = (int)Math.Round((double)s.BitRate / 1000),
                is_hidden = s.IsHidden,
                is_dolby_vision = TSCodecHEVC.IsDolbyVisionStream(s),
                description = s.Description,
            })
            .ToList();

        var audioTracks = primary.SortedStreams
            .Where(s => s.IsAudioStream)
            .Select(s => new
            {
                pid = $"0x{s.PID:X4}",
                codec = s.CodecName,
                language = s.LanguageName,
                language_code = s.LanguageCode,
                bitrate_kbps = (int)Math.Round((double)s.BitRate / 1000),
                is_hidden = s.IsHidden,
                description = s.Description,
            })
            .ToList();

        var payload = new
        {
            input = opts.SanitizeName ?? Path.GetFileName(opts.InputPath),
            version = GetVersionString(),
            disc_title = bdrom.DiscTitle,
            disc_label = bdrom.VolumeLabel,
            disc_size = bdrom.Size,
            protection = bdrom.IsBDPlus ? "BD+" : bdrom.IsUHD ? "AACS2" : "AACS",
            is_uhd = bdrom.IsUHD,
            is_3d = bdrom.Is3D,
            is_50hz = bdrom.Is50Hz,
            selected_playlist = primary.Name,
            selected_playlists = selectedPlaylists.Select(p => p.Name).ToList(),
            all_playlists = allPlaylists.Select(p => new
            {
                name = p.Name,
                length_seconds = Math.Round(p.TotalLength, 3),
                is_valid = p.IsValid,
                total_size = p.TotalSize,
            }).ToList(),
            clips = mainClips,
            video_streams = videoTracks,
            audio_streams = audioTracks,
            warnings,
            file_errors = fileErrors.Keys.ToList(),
        };

        var dir = Path.GetDirectoryName(Path.GetFullPath(opts.JsonOut!));
        if (!string.IsNullOrEmpty(dir)) Directory.CreateDirectory(dir);
        File.WriteAllText(
            opts.JsonOut!,
            JsonSerializer.Serialize(payload, new JsonSerializerOptions { WriteIndented = true }),
            new UTF8Encoding(false));
    }
}
