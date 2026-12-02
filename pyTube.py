class YTDownload:

    def __init__(self, output_path=None):
        self.output_path = output_path or self.default_folder()

    def get_highest_resolution_video(self, yt):
        return yt.streams.filter(progressive=False, file_extension='mp4').order_by('resolution').desc().first()

    def get_highest_resolution_audio(self, yt):
        return yt.streams.filter(only_audio=True).order_by('abr').desc().first()

    def download(self, url, verbose=False, dash=False, start=None, end=None, fast=False):
        from pytubefix import YouTube
        yt = YouTube(url)
        filename = "".join(i for i in yt.title if i not in "\/:*?<>|")

        if verbose:
            self.show_info(yt)

        if start is not None or end is not None:
            self.download_clip(url, yt, filename, start, end, dash=dash, fast=fast)
            return

        if dash:
            print('Downloading DASH streams...')

            video_stream = self.get_highest_resolution_video(yt)
            video_ext = video_stream.mime_type.split("/")[-1]
            filename_video = f"{filename} (Video).{video_ext}"
            self.download_stream(video_stream, filename_video)
            print(
                f"  Video downloaded successfully from '{url}'.\n  File stored at '{self.output_path}/{filename_video}'.")

            audio_stream = self.get_highest_resolution_audio(yt)
            audio_ext = audio_stream.mime_type.split("/")[-1]
            filename_audio = f"{filename} (Audio).{audio_ext}"
            self.download_stream(audio_stream, filename_audio)
            print(
                f"  Audio downloaded successfully from '{url}'.\n  File stored at '{self.output_path}/{filename_audio}'.")

            print('Muxing audio and video...', end=' ')
            self.video_audio_mux(
                f"{self.output_path}/{filename_audio}",
                f"{self.output_path}/{filename_video}",
                f"{self.output_path}/{filename}.{video_ext}")
            print('done!')
            print(
                f"Muxed file stored at '{self.output_path}/{filename}.{video_ext}'.")
            return

        stream = yt.streams.get_highest_resolution()
        if stream is None:
            # The default client doesn't always offer progressive streams
            stream = YouTube(url, client='MWEB').streams.get_highest_resolution()
        ext = stream.mime_type.split("/")[-1]
        self.download_stream(stream, f"{filename}.{ext}")
        print(
            f"Video downloaded successfully from '{url}'. File stored at '{self.output_path}/{filename}.{ext}'.")

    def download_clip(self, url, yt, filename, start=None, end=None, dash=False, fast=False):
        start = self.parse_time(start) or 0
        end = self.parse_time(end)
        if end is None or end > yt.length:
            end = yt.length
        if start >= end:
            print(f"The clip is empty: the video is only {self.format_time(yt.length)} long.")
            return

        clip_name = f"{filename} ({self.format_time(start)}-{self.format_time(end)})".replace(':', '.')
        print(f"Downloading clip from {self.format_time(start)} to {self.format_time(end)}...")

        if dash:
            streams = self.get_clip_streams(url, yt, dash=True)
            if len(streams) == 2:
                self.download_clip_ffmpeg(url, streams, clip_name, start, end, fast)
                return
            # YouTube often serves the DASH streams only through SABR
            if self.download_clip_sabr(url, yt, clip_name, start, end):
                return
            print("  DASH streams are not available for this clip. Falling back to the progressive stream.")

        streams = self.get_clip_streams(url, yt)
        if not streams:
            print("No stream that allows downloading a clip was found for this video.")
            return
        self.download_clip_ffmpeg(url, streams, clip_name, start, end, fast)

    def get_clip_streams(self, url, yt, dash=False):
        # SABR streams can't be read by ffmpeg, so look for plain ones,
        # trying other YouTube clients if needed
        from pytubefix import YouTube
        for client in (None, 'MWEB', 'ANDROID_VR', 'TV', 'WEB'):
            try:
                streams = (yt if client is None else YouTube(url, client=client)).streams
            except Exception:
                continue
            if dash:
                video = next((s for s in streams.filter(only_video=True, file_extension='mp4').order_by('resolution').desc()
                              if not s.is_sabr), None)
                audio = next((s for s in streams.filter(only_audio=True).order_by('abr').desc()
                              if not s.is_sabr), None)
                if video and audio:
                    return [video, audio]
            else:
                stream = next((s for s in streams.filter(progressive=True).order_by('resolution').desc()
                               if not s.is_sabr), None)
                if stream:
                    return [stream]
        return []

    def download_clip_ffmpeg(self, url, streams, clip_name, start, end, fast=False):
        # ffmpeg seeks in the remote stream, so only the clip is downloaded
        import os
        import subprocess
        ext = streams[0].mime_type.split("/")[-1]
        out_path = f"{self.output_path}/{clip_name}.{ext}"
        print(f"  Quality: {streams[0].resolution}")

        cmd = ['ffmpeg', '-y', '-hide_banner', '-loglevel', 'error', '-stats']
        for stream in streams:
            cmd += ['-ss', f"{start}", '-t', f"{end - start}", '-i', stream.url]
        if len(streams) == 2:
            cmd += ['-map', '0:v:0', '-map', '1:a:0']
        if fast:
            cmd += ['-c', 'copy']
        else:
            cmd += ['-c:v', 'libx264', '-preset', 'veryfast', '-crf', '20', '-c:a', 'aac']
        cmd.append(out_path)

        try:
            subprocess.run(cmd, check=True)
        except (OSError, subprocess.CalledProcessError) as e:
            if os.path.exists(out_path):
                os.remove(out_path)
            print("The following error has occurred:")
            print(e)
            return
        print(
            f"Clip downloaded successfully from '{url}'. File stored at '{out_path}'.")

    def download_clip_sabr(self, url, yt, clip_name, start, end):
        import sabr_range
        stream = sabr_range.get_highest_resolution_video(yt, url=url)
        if stream is None:
            return False
        out_path = f"{self.output_path}/{clip_name}.mp4"
        print(f"  Quality: {stream.resolution} (SABR stream)")
        try:
            sabr_range.download_range(url, stream.itag, start, end, out_path)
        except Exception as e:
            print("The following error has occurred:")
            print(e)
            return False
        print(
            f"Clip downloaded successfully from '{url}'. File stored at '{out_path}'.")
        return True

    def parse_time(self, time):
        # Accepts SS, MM:SS or HH:MM:SS
        if time is None:
            return None
        seconds = 0
        for part in str(time).split(':'):
            seconds = seconds * 60 + float(part)
        return seconds

    def format_time(self, seconds):
        seconds = int(seconds)
        return f"{seconds // 3600:02d}:{seconds % 3600 // 60:02d}:{seconds % 60:02d}"

    def default_folder(self):
        import os
        return os.path.join(os.path.expanduser('~'), "Downloads")

    def show_info(self, yt):
        print('Title:', yt.title)
        print('Author:', yt.author)
        print('Published date:', yt.publish_date.strftime("%Y-%m-%d"))
        print('Number of views:', yt.views)
        print('Length of video:', yt.length, 'seconds')

    def download_stream(self, stream, filename):
        try:
            stream.download(output_path=self.output_path, filename=filename)
        except Exception as e:
            print("The following error has occurred:")
            print(e)

    def video_audio_mux(self, path_audiosource, path_imagesource, out_video_path):
        import ffmpeg
        video = ffmpeg.input(path_imagesource).video
        audio = ffmpeg.input(path_audiosource).audio
        ffmpeg.output(audio, video, out_video_path,
                      vcodec='copy', acodec='copy', loglevel='quiet').run()


def parse_arguments():
    import argparse
    import sys

    # Default folder
    downloader = YTDownload()
    DEFAULT_FOLDER = downloader.default_folder()

    # Create parser
    parser = argparse.ArgumentParser()
    parser.add_argument('url', nargs='?', default=None)
    parser.add_argument('output_path', nargs='?', default=DEFAULT_FOLDER)
    parser.add_argument('-v', '--verbose', action='store_true',
                        help="use this flag to show more information about the download")
    parser.add_argument('-d', '--dash', action='store_true',
                        help="use this flag to download DASH streams (higher quality but video and audio are downloaded separately and then muxed)")
    parser.add_argument('-s', '--start', default=None,
                        help="use this option to download only a clip starting at START (SS, MM:SS or HH:MM:SS)")
    parser.add_argument('-e', '--end', default=None,
                        help="use this option to download only a clip ending at END (SS, MM:SS or HH:MM:SS)")
    parser.add_argument('-f', '--fast', action='store_true',
                        help="use this flag to download the clip without re-encoding it (much faster but the clip may start a few seconds earlier)")

    # Parse args
    args = sys.argv[1::]
    output_path = parser.parse_args(args).output_path
    url = parser.parse_args(args).url
    verbose = parser.parse_args(args).verbose
    dash = parser.parse_args(args).dash
    start = parser.parse_args(args).start
    end = parser.parse_args(args).end
    fast = parser.parse_args(args).fast
    if not url:
        parser.print_help()
        exit()
        # raise Exception("Please, specify a URL. To see usage, run with -h flag")
    try:
        start_seconds = downloader.parse_time(start) or 0
        end_seconds = downloader.parse_time(end)
    except ValueError:
        parser.error("times must be given as SS, MM:SS or HH:MM:SS")
    if end_seconds is not None and end_seconds <= start_seconds:
        parser.error("the end of the clip must be after its start")
    return url, output_path, verbose, dash, start, end, fast


if __name__ == "__main__":
    url, output_path, verbose, dash, start, end, fast = parse_arguments()

    downloader = YTDownload(output_path=output_path)
    downloader.download(url, verbose=verbose, dash=dash, start=start, end=end, fast=fast)
