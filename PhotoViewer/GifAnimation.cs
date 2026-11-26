using System.Diagnostics;
using System.IO;
using System.Windows;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using System.Windows.Threading;

namespace PhotoViewer;

/// <summary>
/// Decoded image result: always provides a frozen initial <see cref="BitmapSource"/>, plus
/// immutable <see cref="GifAnimationData"/> when the file is a multi-frame animated GIF.
/// </summary>
public sealed class DecodedImage
{
    public BitmapSource Image { get; }
    public GifAnimationData? Animation { get; }
    public bool IsAnimated => Animation is not null;
    public int FrameCount => Animation?.FrameCount ?? 1;

    public DecodedImage(BitmapSource image, GifAnimationData? animation = null)
    {
        Image = image;
        Animation = animation;
    }
}

/// <summary>
/// Immutable, thread-safe representation of a decoded multi-frame GIF.
/// Typical GIFs store pre-composited frozen frames for zero-CPU playback; very large GIFs
/// fall back to compact raw sub-frames composited on demand onto a single reusable canvas.
/// </summary>
public sealed class GifAnimationData
{
    public int CanvasWidth { get; }
    public int CanvasHeight { get; }
    public int FrameCount { get; }
    public int[] DelaysMs { get; }
    internal BitmapSource[]? PrecompositedFrames { get; }
    internal GifRawFrame[]? RawFrames { get; }

    private GifAnimationData(
        int canvasWidth,
        int canvasHeight,
        int[] delaysMs,
        BitmapSource[]? precompositedFrames,
        GifRawFrame[]? rawFrames)
    {
        CanvasWidth = canvasWidth;
        CanvasHeight = canvasHeight;
        DelaysMs = delaysMs;
        FrameCount = delaysMs.Length;
        PrecompositedFrames = precompositedFrames;
        RawFrames = rawFrames;
    }

    internal static GifAnimationData FromPrecomposited(
        int canvasWidth, int canvasHeight, BitmapSource[] frames, int[] delaysMs) =>
        new(canvasWidth, canvasHeight, delaysMs, frames, rawFrames: null);

    internal static GifAnimationData FromRawFrames(
        int canvasWidth, int canvasHeight, GifRawFrame[] rawFrames, int[] delaysMs) =>
        new(canvasWidth, canvasHeight, delaysMs, precompositedFrames: null, rawFrames);
}

internal sealed class GifRawFrame
{
    public int Left { get; }
    public int Top { get; }
    public int Width { get; }
    public int Height { get; }
    public int Disposal { get; }
    public int DelayMs { get; }

    // Either Indexed8 + BGRA palette (1 byte/pixel) or raw BGRA32 bytes (4 bytes/pixel).
    public byte[] Pixels { get; }
    public uint[]? PaletteBgra { get; }

    public GifRawFrame(
        int left, int top, int width, int height,
        int disposal, int delayMs, byte[] pixels, uint[]? paletteBgra)
    {
        Left = left;
        Top = top;
        Width = width;
        Height = height;
        Disposal = disposal;
        DelayMs = delayMs;
        Pixels = pixels;
        PaletteBgra = paletteBgra;
    }
}

/// <summary>
/// Decodes GIF87a/GIF89a files via WIC (<see cref="GifBitmapDecoder"/>), compositing
/// frame offsets, binary transparency, and GIF disposal methods (0/1/2/3) on any thread.
/// </summary>
public static class GifDecoder
{
    // Cap pre-composited RGBA memory per GIF so massive high-res/long GIFs switch to
    // on-demand canvas compositing instead of exhausting RAM.
    private const long MaxPrecompositeBytes = 96L * 1024 * 1024;

    /// <summary>
    /// Attempt to decode <paramref name="path"/> as a GIF. Returns <c>null</c> if the file
    /// does not have a valid GIF header so callers can fall back to generic WIC decoding.
    /// </summary>
    public static DecodedImage? TryDecode(string path)
    {
        byte[] bytes = File.ReadAllBytes(path);
        if (!HasGifHeader(bytes))
            return null;

        using var ms = new MemoryStream(bytes, writable: false);
        var decoder = new GifBitmapDecoder(
            ms,
            BitmapCreateOptions.PreservePixelFormat | BitmapCreateOptions.IgnoreColorProfile,
            BitmapCacheOption.OnLoad);

        int count = decoder.Frames.Count;
        if (count == 0)
            return null;

        int canvasWidth = 0;
        int canvasHeight = 0;
        if (decoder.Metadata is BitmapMetadata containerMeta)
        {
            canvasWidth = ReadInt(containerMeta, "/logscrdesc/Width");
            canvasHeight = ReadInt(containerMeta, "/logscrdesc/Height");
        }

        var rawFrames = new GifRawFrame[count];
        var delaysMs = new int[count];

        int maxRight = 0;
        int maxBottom = 0;
        for (int i = 0; i < count; i++)
        {
            BitmapFrame frame = decoder.Frames[i];
            var meta = frame.Metadata as BitmapMetadata;

            int left = ReadInt(meta, "/imgdesc/Left");
            int top = ReadInt(meta, "/imgdesc/Top");
            int disposal = ReadInt(meta, "/grctlext/Disposal");
            int delayCs = ReadInt(meta, "/grctlext/Delay");
            // Standard browser behavior: GIF delays of 0 or 10 ms (< 20 ms) normalize to 100 ms.
            int delayMs = delayCs <= 1 ? 100 : delayCs * 10;

            int fw = frame.PixelWidth;
            int fh = frame.PixelHeight;
            maxRight = Math.Max(maxRight, left + fw);
            maxBottom = Math.Max(maxBottom, top + fh);

            (byte[] pixels, uint[]? palette) = ExtractFramePixels(frame);
            rawFrames[i] = new GifRawFrame(left, top, fw, fh, disposal, delayMs, pixels, palette);
            delaysMs[i] = delayMs;
        }

        if (canvasWidth <= 0) canvasWidth = maxRight;
        if (canvasHeight <= 0) canvasHeight = maxBottom;
        if (canvasWidth <= 0 || canvasHeight <= 0)
            return null;

        // Single-frame GIF: composite onto the logical canvas and return as a static image.
        if (count == 1)
        {
            var singleCompositor = new GifCanvasCompositor(canvasWidth, canvasHeight, needsBackup: false);
            singleCompositor.RenderFrame(rawFrames[0], isFirstFrame: true);
            return new DecodedImage(singleCompositor.CreateFrozenBitmap(), animation: null);
        }

        bool needsBackup = Array.Exists(rawFrames, static f => f.Disposal == 3);
        long totalBytes = (long)canvasWidth * canvasHeight * 4L * count;

        if (totalBytes <= MaxPrecompositeBytes)
        {
            var compositor = new GifCanvasCompositor(canvasWidth, canvasHeight, needsBackup);
            var composited = new BitmapSource[count];
            for (int i = 0; i < count; i++)
            {
                compositor.RenderFrame(rawFrames[i], isFirstFrame: i == 0);
                composited[i] = compositor.CreateFrozenBitmap();
            }

            var anim = GifAnimationData.FromPrecomposited(canvasWidth, canvasHeight, composited, delaysMs);
            return new DecodedImage(composited[0], anim);
        }
        else
        {
            // Very large GIF: pre-render frame 0 for immediate display and stream remaining frames.
            var firstCompositor = new GifCanvasCompositor(canvasWidth, canvasHeight, needsBackup: false);
            firstCompositor.RenderFrame(rawFrames[0], isFirstFrame: true);
            var firstFrame = firstCompositor.CreateFrozenBitmap();

            var anim = GifAnimationData.FromRawFrames(canvasWidth, canvasHeight, rawFrames, delaysMs);
            return new DecodedImage(firstFrame, anim);
        }
    }

    private static bool HasGifHeader(byte[] bytes)
    {
        return bytes.Length >= 6 &&
               bytes[0] == (byte)'G' &&
               bytes[1] == (byte)'I' &&
               bytes[2] == (byte)'F' &&
               bytes[3] == (byte)'8' &&
               (bytes[4] == (byte)'7' || bytes[4] == (byte)'9') &&
               bytes[5] == (byte)'a';
    }

    private static (byte[] pixels, uint[]? paletteBgra) ExtractFramePixels(BitmapFrame frame)
    {
        int w = frame.PixelWidth;
        int h = frame.PixelHeight;

        if (frame.Format == PixelFormats.Indexed8 && frame.Palette is { Colors.Count: > 0 } pal)
        {
            var indexed = new byte[w * h];
            frame.CopyPixels(indexed, w, 0);

            var colors = pal.Colors;
            var table = new uint[256];
            int n = Math.Min(colors.Count, 256);
            for (int i = 0; i < n; i++)
            {
                Color c = colors[i];
                table[i] = (uint)(c.B | (c.G << 8) | (c.R << 16) | (c.A << 24));
            }
            return (indexed, table);
        }

        BitmapSource bgra = frame.Format == PixelFormats.Bgra32
            ? frame
            : new FormatConvertedBitmap(frame, PixelFormats.Bgra32, null, 0);
        int stride = w * 4;
        var buf = new byte[stride * h];
        bgra.CopyPixels(buf, stride, 0);
        return (buf, null);
    }

    private static int ReadInt(BitmapMetadata? meta, string query)
    {
        if (meta is null) return 0;
        try
        {
            if (meta.ContainsQuery(query))
            {
                object? val = meta.GetQuery(query);
                if (val is not null)
                    return Convert.ToInt32(val);
            }
        }
        catch
        {
            // Missing or malformed metadata chunk — fall back to 0.
        }
        return 0;
    }
}

/// <summary>
/// Stateful BGRA32 canvas compositor implementing GIF89a frame placement and disposal methods.
/// </summary>
internal sealed class GifCanvasCompositor
{
    public int Width { get; }
    public int Height { get; }
    public int Stride { get; }
    public byte[] Canvas { get; }

    private readonly byte[]? _backup;
    private bool _hasBackup;
    private int _prevDisposal;
    private int _prevLeft;
    private int _prevTop;
    private int _prevWidth;
    private int _prevHeight;

    public GifCanvasCompositor(int width, int height, bool needsBackup)
    {
        Width = width;
        Height = height;
        Stride = width * 4;
        Canvas = new byte[Stride * height];
        if (needsBackup)
            _backup = new byte[Canvas.Length];
    }

    public void RenderFrame(GifRawFrame frame, bool isFirstFrame)
    {
        if (isFirstFrame)
        {
            Array.Clear(Canvas, 0, Canvas.Length);
            _hasBackup = false;
        }
        else
        {
            ApplyPreviousDisposal();
        }

        if (frame.Disposal == 3 && _backup is not null)
        {
            Buffer.BlockCopy(Canvas, 0, _backup, 0, Canvas.Length);
            _hasBackup = true;
        }

        BlitFrame(frame);

        _prevDisposal = frame.Disposal;
        _prevLeft = frame.Left;
        _prevTop = frame.Top;
        _prevWidth = frame.Width;
        _prevHeight = frame.Height;
    }

    public BitmapSource CreateFrozenBitmap()
    {
        var bmp = BitmapSource.Create(
            Width, Height, 96, 96,
            PixelFormats.Bgra32, null, Canvas, Stride);
        bmp.Freeze();
        return bmp;
    }

    private void ApplyPreviousDisposal()
    {
        if (_prevDisposal == 2)
        {
            // Restore to background: clear previous frame's rectangle to transparent.
            int x0 = Math.Max(0, _prevLeft);
            int y0 = Math.Max(0, _prevTop);
            int x1 = Math.Min(Width, _prevLeft + _prevWidth);
            int y1 = Math.Min(Height, _prevTop + _prevHeight);
            if (x0 < x1 && y0 < y1)
            {
                int rowBytes = (x1 - x0) * 4;
                for (int y = y0; y < y1; y++)
                    Array.Clear(Canvas, y * Stride + x0 * 4, rowBytes);
            }
        }
        else if (_prevDisposal == 3 && _hasBackup && _backup is not null)
        {
            // Restore to previous: revert canvas to state before the previous frame was drawn.
            Buffer.BlockCopy(_backup, 0, Canvas, 0, Canvas.Length);
        }
    }

    private void BlitFrame(GifRawFrame frame)
    {
        int x0 = Math.Max(0, frame.Left);
        int y0 = Math.Max(0, frame.Top);
        int x1 = Math.Min(Width, frame.Left + frame.Width);
        int y1 = Math.Min(Height, frame.Top + frame.Height);
        if (x0 >= x1 || y0 >= y1) return;

        if (frame.PaletteBgra is { } palette)
        {
            byte[] src = frame.Pixels;
            int fw = frame.Width;
            for (int y = y0; y < y1; y++)
            {
                int srcRow = (y - frame.Top) * fw;
                int dstRow = y * Stride;
                for (int x = x0; x < x1; x++)
                {
                    uint bgra = palette[src[srcRow + (x - frame.Left)]];
                    byte a = (byte)(bgra >> 24);
                    if (a == 0) continue;

                    int di = dstRow + x * 4;
                    Canvas[di] = (byte)bgra;
                    Canvas[di + 1] = (byte)(bgra >> 8);
                    Canvas[di + 2] = (byte)(bgra >> 16);
                    Canvas[di + 3] = a;
                }
            }
        }
        else
        {
            byte[] src = frame.Pixels;
            int srcStride = frame.Width * 4;
            for (int y = y0; y < y1; y++)
            {
                int srcRow = (y - frame.Top) * srcStride;
                int dstRow = y * Stride;
                for (int x = x0; x < x1; x++)
                {
                    int si = srcRow + (x - frame.Left) * 4;
                    byte a = src[si + 3];
                    if (a == 0) continue;

                    int di = dstRow + x * 4;
                    if (a == 255)
                    {
                        Canvas[di] = src[si];
                        Canvas[di + 1] = src[si + 1];
                        Canvas[di + 2] = src[si + 2];
                        Canvas[di + 3] = 255;
                    }
                    else
                    {
                        int invA = 255 - a;
                        int dstA = Canvas[di + 3];
                        int outA = a + (dstA * invA + 127) / 255;
                        if (outA > 0)
                        {
                            Canvas[di] = (byte)((src[si] * a + Canvas[di] * dstA * invA / 255) / outA);
                            Canvas[di + 1] = (byte)((src[si + 1] * a + Canvas[di + 1] * dstA * invA / 255) / outA);
                            Canvas[di + 2] = (byte)((src[si + 2] * a + Canvas[di + 2] * dstA * invA / 255) / outA);
                            Canvas[di + 3] = (byte)outA;
                        }
                    }
                }
            }
        }
    }
}

/// <summary>
/// UI-thread animation driver that plays a <see cref="GifAnimationData"/> in an infinite loop.
/// </summary>
public sealed class GifPlayer : IDisposable
{
    private readonly GifAnimationData _data;
    private readonly DispatcherTimer _timer;
    private readonly Stopwatch _clock = new();
    private readonly GifCanvasCompositor? _compositor;
    private readonly WriteableBitmap? _streamingBitmap;
    private readonly Int32Rect _fullRect;

    private int _frameIndex;
    private long _nextFrameDueMs;
    private bool _disposed;

    public BitmapSource CurrentFrame { get; private set; }
    public int CurrentFrameIndex => _frameIndex;
    public int FrameCount => _data.FrameCount;
    public int CompletedLoops { get; private set; }

    public event Action<BitmapSource>? FrameChanged;

    public GifPlayer(GifAnimationData data)
    {
        _data = data;
        _fullRect = new Int32Rect(0, 0, data.CanvasWidth, data.CanvasHeight);

        if (data.PrecompositedFrames is not null)
        {
            CurrentFrame = data.PrecompositedFrames[0];
        }
        else
        {
            var raw = data.RawFrames!;
            bool needsBackup = Array.Exists(raw, static f => f.Disposal == 3);
            _compositor = new GifCanvasCompositor(data.CanvasWidth, data.CanvasHeight, needsBackup);
            _streamingBitmap = new WriteableBitmap(
                data.CanvasWidth, data.CanvasHeight, 96, 96, PixelFormats.Bgra32, null);
            _compositor.RenderFrame(raw[0], isFirstFrame: true);
            _streamingBitmap.WritePixels(_fullRect, _compositor.Canvas, _compositor.Stride, 0);
            CurrentFrame = _streamingBitmap;
        }

        _timer = new DispatcherTimer(DispatcherPriority.Render);
        _timer.Tick += OnTick;
    }

    public void Start()
    {
        if (_disposed || _data.FrameCount <= 1) return;
        int delay = _data.DelaysMs[_frameIndex];
        _clock.Restart();
        _nextFrameDueMs = delay;
        _timer.Interval = TimeSpan.FromMilliseconds(delay);
        _timer.Start();
    }

    public void Stop()
    {
        _timer.Stop();
        _clock.Stop();
    }

    public void Dispose()
    {
        if (_disposed) return;
        _disposed = true;
        _timer.Stop();
        _timer.Tick -= OnTick;
        _clock.Stop();
        FrameChanged = null;
    }

    private void OnTick(object? sender, EventArgs e)
    {
        if (_disposed) return;

        int next = _frameIndex + 1;
        if (next >= _data.FrameCount)
        {
            next = 0;
            CompletedLoops++;
        }
        _frameIndex = next;

        if (_data.PrecompositedFrames is { } frames)
        {
            CurrentFrame = frames[_frameIndex];
        }
        else if (_compositor is not null && _streamingBitmap is not null && _data.RawFrames is { } raw)
        {
            _compositor.RenderFrame(raw[_frameIndex], isFirstFrame: _frameIndex == 0);
            _streamingBitmap.WritePixels(_fullRect, _compositor.Canvas, _compositor.Stride, 0);
            CurrentFrame = _streamingBitmap;
        }

        FrameChanged?.Invoke(CurrentFrame);

        // Compensate for timer jitter so playback stays true to frame delays without
        // spiraling if the UI thread was temporarily paused (e.g. window drag/sleep).
        int delay = _data.DelaysMs[_frameIndex];
        long nowMs = _clock.ElapsedMilliseconds;
        _nextFrameDueMs += delay;
        if (_nextFrameDueMs <= nowMs)
            _nextFrameDueMs = nowMs + delay;

        _timer.Interval = TimeSpan.FromMilliseconds(Math.Max(1, _nextFrameDueMs - nowMs));
    }
}
