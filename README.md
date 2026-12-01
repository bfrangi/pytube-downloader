# Python YouTube Downloader

Simple CLI for downloading youtube videos from the command line.

## Setup

To set this CLI up, please follow these steps:

1. Clone the repo to your preferred location:

    ```
    git clone https://github.com/bfrangi/pytube-downloader.git
    ```
2. Install `pytube`:

    ```
    pip install -U pytube pytubefix ffmpeg-python
    ```
3. Navigate to your home folder:

    ```
    cd ~
    ```

4. Open up your `.bashrc` or `.zshrc` file.
5. Add the following alias, replacing `/path/to/pytube-downloader` with the path to the cloned repo:

    ```
    alias pytube="python3 /path/to/pytube-downloader/pyTube.py"
    ```
6. Restart your terminal
7. Now you can simply use the downloader as:

    ```
    pytube [url] [output_path]
    ```

## Usage

Use the `--help` flag to see usage information. 

```
>>> pytube --help
usage: pyTube.py [-h] [-v] [-d] [-s START] [-e END] [-f] [url] [output_path]

positional arguments:
  url
  output_path

options:
  -h, --help            show this help message and exit
  -v, --verbose         use this flag to show more information about the download
  -d, --dash            use this flag to download DASH streams (higher quality but video and audio
                        are downloaded separately and then muxed)
  -s START, --start START
                        use this option to download only a clip starting at START (SS, MM:SS or
                        HH:MM:SS)
  -e END, --end END     use this option to download only a clip ending at END (SS, MM:SS or
                        HH:MM:SS)
  -f, --fast            use this flag to download the clip without re-encoding it (much faster but
                        the clip may start a few seconds earlier)

```

### Downloading a clip

Use the `-s` and `-e` options to download only a clip of the video. Times can be given as `SS`, `MM:SS` or `HH:MM:SS`. Only the clip is downloaded, so this is much faster than downloading the whole video and trimming it afterwards. It requires `ffmpeg` to be installed.

```
>>> pytube -s 1:30 -e 2:45 [url]            # from 1:30 to 2:45
>>> pytube -s 1:30 [url]                    # from 1:30 to the end
>>> pytube -e 30 [url]                      # first 30 seconds
>>> pytube -d -s 2:00:00 -e 2:10:00 [url]   # from 2:00:00 to 2:10:00 in the highest quality
```

The clip is re-encoded so that it starts exactly at the given time. Use the `-f` flag to download it without re-encoding, which is much faster but the clip may start a few seconds earlier.

YouTube now serves the DASH streams of many videos only through SABR, which `ffmpeg` can't read. In that case, clips downloaded with the `-d` flag are fetched through SABR by `sabr_range.py`, which still downloads only the clip. If that fails, the progressive stream is used instead (usually 360p).
