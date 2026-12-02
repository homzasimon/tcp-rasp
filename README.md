# TCP Pulse

Measure how long a small request takes to travel to a TCP server and back. The desktop app plots each reply as it arrives, shows median and 95th-percentile latency, and exports the samples as CSV. Use the included server on a Raspberry Pi or another computer, or try the local demo with one click.

![TCP Pulse showing 30 replies from a local companion server, a latency chart, and individual sample timings](docs/desktop.png)

## Try it locally

Use Python 3.10 or newer. The client and server use the Python standard library. Download and extract this repository, or clone it with Git.

```bash
git clone https://github.com/homzasimon/tcp-rasp.git
cd tcp-rasp
```

From the project directory, choose a command for your platform.

| Platform | Open the desktop app | Run a five-sample terminal demo |
| --- | --- | --- |
| Windows PowerShell | `py -m tcp_pulse` | `py -m tcp_pulse demo --count 5` |
| Linux or macOS | `python3 -m tcp_pulse` | `python3 -m tcp_pulse demo --count 5` |

Click **Local demo** to start a temporary server on this computer. It uses a free loopback port and the sample count and interval in the form. Click **Stop** to keep a partial run, or **Export CSV** after a run to save it. A new run replaces the previous table.

The desktop app uses Tkinter. On Fedora the package is `python3-tkinter`. On Debian and Raspberry Pi OS it is `python3-tk`. The terminal demo and headless server work with Python alone.

## Measure between two computers

1. Put a copy of the project on each computer. Choose an address assigned to the server computer that the client can reach.
2. On the server, replace `SERVER_IP` with that local address and start the listener.

   ```bash
   python3 -m tcp_pulse serve --bind SERVER_IP --port 8765
   ```

   On a Raspberry Pi with Tailscale, this binds directly to the Pi's tailnet address and prints the endpoint.

   ```bash
   python3 -m tcp_pulse serve --bind "$(tailscale ip -4)"
   ```

3. On the client, open the desktop app, enter that same IP and port, then click **Run test**. For a terminal report on Windows, run the following in PowerShell.

   ```powershell
   py -m tcp_pulse run SERVER_IP --port 8765 --count 30 --interval 500 --csv session.csv
   ```

The listener defaults to `127.0.0.1:8765`. For a two-device test, both the network and the server's firewall must allow TCP to the selected address and port. The companion service handles up to 16 simultaneous clients and closes idle connections after 30 seconds. Press **Ctrl+C** on the server to stop it.

## Read a session

| Measurement | Meaning |
| --- | --- |
| Round trip | Elapsed time from sending the probe until its complete matching reply arrives. The timer starts after the TCP connection opens. |
| Replies / attempts | Successful exchanges divided by all recorded attempts, including connection failures and timeouts. |
| Median | Middle successful round-trip time. With an even number of replies, it averages the middle two. |
| 95th percentile | The successful timing at rank `ceil(0.95 × replies)` when sorted from fastest to slowest. |
| Maximum | Slowest successful round trip in the session. |

Each probe and reply is eight bytes. The first four identify a versioned request (`TPQ1`) or reply (`TPA1`). The next four hold an unsigned sequence number in network byte order. The server and client read until they have a complete record. A single TCP connection carries successive probes. After a timeout, disconnect or unexpected reply, the next attempt opens a fresh connection.

The chart shows the latest 60 attempts. A cross marks a failed application exchange. TCP can retransmit a dropped packet before the deadline, so these failures do not measure packet loss. A loopback run includes scheduling on the local machine. A two-device run also includes the path between the devices.

## Terminal options

| Option for `run` and `demo` | Default | Range or behavior |
| --- | --- | --- |
| `--count` | 30 | 1–1,000 attempts |
| `--interval MS` | 500 | 100–10,000 ms between a completed attempt and the next one |
| `--timeout MS` | 1,500 | 100–10,000 ms for a connection attempt or one probe exchange |
| `--csv PATH` | Off | Write one row per attempt, replacing the file after the export completes |

CSV columns include the host, port, sequence number, UTC timestamp, status, round-trip time in milliseconds and error detail. Failed attempts have an empty timing field. A complete terminal run exits with code `0` when every probe succeeds or `1` when any attempt fails. Invalid arguments return `2`. Ctrl+C during measurement exports completed attempts when a CSV path is supplied.

## Run the tests

```bash
python3 -m unittest discover -s tests -v
```

The tests exercise the real client and server, stream framing, concurrent connections, timeout recovery, CSV output and the desktop controls. On headless Linux, use `xvfb-run -a python3 -m unittest discover -s tests -v` to include the Tk tests.

## License

[MIT License](LICENSE)
