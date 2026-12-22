# Downloads

A night weighs terabytes: nothing makes it into an archive on demand. The *Download* menu of the viewer offers:

- **an extract**: the frames of the object selected with a second on each side (or two seconds around the frame
  shown, or the range typed), at most 2 GB of frames (`downloads.extract_max_gb` of the settings). It is a ZIP holding a session
  folder that `formats.open_session` reads like the original: the segments, raw (`.bin`) or compressed without loss
  (`.binz`), their times (`.csv`), a `session_*.json` with the image size and format only (frames recorded with two
  settings of the camera, across a restart of the acquisition, are extracted apart), the labels of these frames
  (`labels.json`, frames counted from the first frame of the extract, negative when a label starts before it), a
  `README.txt` (licence, citation, how to read) and `SHA256SUMS`. Its weight is asked first (`&check=1`), and the
  server refuses (413) what is too heavy. Two extracts are made at a time and four made or being sent, one per address
  at a time and twenty per address in ten minutes (`downloads.extracts_per_10min`). An extract waits in `cache/tmp/` (never in the data, nor in a
  `/tmp` held in memory) until it is sent;
- **an extract as a FITS cube**, for the tools of astronomy (astropy, ds9): `frames.fits` (width × height × frames,
  16-bit integers, the values MeteorLink reads, rows counted upwards as FITS does; `DATE-OBS`, `EXPTIME`, the pixel
  format and the frame rate in its header), `frames.csv` (the UTC time of every frame: they are not evenly spaced
  when the camera lost some), the labels, a README and the sums. Same limits; 16 bits a pixel weigh more than the
  12 of the camera;
- **an extract for RMS** (the Global Meteor Network): FF files of 256 frames (the last one
  fewer), each the four 8-bit images RMS makes (the largest value of each pixel, the frame where it came, the mean
  and the standard deviation of the others), of the 8-bit frames [FMDT](https://github.com/alsoc/fmdt) got during the night (the black level and the
  shift of the acquisition: `runner.frame8`, the same as the runner of requests); an FTPdetectinfo of the meteors of
  the published ground truth (one per FF file they cross, their points along the line from the first to the last,
  uncalibrated); the times, the labels, a README and the sums. The tools of RMS open it as it is, and so does the
  reader `rms-ff` (`dev/test_catalog.py` reads it back). The station code of the names comes from the id of the
  dataset (not an RMS station). Needs numpy on the server (`meteorlink/review/formats/rms_write.py`, shared);
- **a video** (MP4, H.264 when ffmpeg has it, else MPEG-4), when the server has `ffmpeg` (a program apart, on the
  PATH; without it the menu offers none): the same frames as the viewer shows them, 8 bits with the gain, the curve
  and the automatic levels of *Image* (taken once, on the middle frame, so that the sky does not flicker), the whole
  image (reduced as little as needed to fit 1920×1200 pixels) or the part around the object selected (4:3, with a
  margin, 320 pixels wide at least), at the
  speed of the night or slowed ×½, ×¼. At most a minute of frames. Its metadata say which frames, the UTC time of the
  first, the address of the viewer at that frame and the licence. To look at and to show, not to measure: the data
  are the extracts (`meteorlink/review/video.py` on the server, `app/replay/video.js` in the page: shared by both
  applications, MeteorLink Campaign offers it from its ground truth bar).
  **Drawn over the frames**, as the visitor chooses (`ov=gt,fmdt,time`, `review/overlay.py`, needs numpy): the labels
  (a box, G1..., the way it went, in the colour of its class), the meteors FMDT detected (T12..., orange), the UTC
  time of each frame. **Made in a queue** (`catalog/videojobs.py`): transcoding costs, so the server makes
  `videos.workers` at a time and keeps `videos.queue_max` waiting; the menu says whether it starts at once or how
  many wait, then follows the video (its place, how far it went) and downloads it when made (`POST /api/video/job`,
  `GET /api/video/job?id=`, `GET /api/video/file?id=`, `POST /api/video/job/cancel`). One address may have
  `videos.per_visitor` asked and not downloaded (an account `videos.per_account`), and ask `videos.visitor_daily` a
  day (`videos.account_daily`); a video made waits an hour in `cache/videos/`, then goes;
- **the whole session**, file by file, for a download tool that resumes: a manifest of their addresses
  (`/f/<dataset>/<session>/<file>`, byte ranges served), and the command
  `wget -x -nH --cut-dirs=1 -c -i "<site>/api/manifest?d=<dataset>&s=<session>"` which puts them in
  `<dataset>/<session>/`, with one `session_*.json` per start of the acquisition. The page of a dataset gives the
  manifest of all its sessions. The command is all one needs: wget reads the manifest itself (`-i URL`); the
  manifest is there for the other tools (a download manager, a script), as a list of addresses or as JSON with the
  size of each file. Without wget (Windows), curl does the same: `fmt=curl` is a config of curl (an url and its
  output per file, folders made, resumed), and the page gives `curl.exe -s "<manifest>&fmt=curl" | curl.exe -K -`
  (curl.exe: part of Windows 10 and 11; in PowerShell 5 "curl" is another command), or `curl` on macOS and Linux;
- **the small files**: FMDT detections (CSV), the published ground truth (JSON), the fmdt-check file.

**A day's downloads.** Without an account, one place (an IPv4 address, an IPv6 /56) takes at most
`downloads.visitor_daily_gb` a day (20 GB by default; 0: no limit), counted in what was sent (extracts, videos and
files); an account takes `downloads.account_daily_gb` (0 by default: no limit). The day is the UTC day. What is left
is shown in the *Download* menu of the viewer and the panel of a dataset (`/api/quota`); an extract heavier than
what is left is refused before it is made (`check=1` says it), and a request beyond it is refused (429) with
`Retry-After` until 00:00 UTC. What a download needs is held when it starts and what it did not send is given back
at its end, so that downloads at the same time cannot go beyond the limit together. The counts are in `cache/quota.json`: per place, a hash keyed by `proposals/.key`, never
the address, 20 000 places a day at most, nothing kept from the days before.

A refusal because the site is busy (503) or because of the limits (429) says when to try again (`Retry-After`). A
download still slower than 32 KB/s on average after five minutes is cut: it held a place others wait for (`wget -c`
resumes a file; an extract is asked again).

Every download is written in `CATALOG/logs/downloads.jsonl` (what, which frames or file, how many bytes; no address,
no name of a visitor): what is used.
