// Display server for the LED matrix: receives raw RGB24 frames from Piano Falls over TCP
// and puts each one on the panels for exactly one panel refresh.
//
// After each frame goes on the panels, the server replies with the time it did so: an
// int64, little-endian, nanoseconds of CLOCK_MONOTONIC. Piano Falls uses these replies to
// pace its frames to the refresh and to time what each frame shows (see FrameSender in
// pianofalls/rpi_display.py).
//
// usage: frame_server PORT [--led-* options]

#include "led-matrix.h"

#include <errno.h>
#include <netinet/in.h>
#include <netinet/tcp.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/socket.h>
#include <time.h>
#include <unistd.h>

#include <vector>

using rgb_matrix::Color;
using rgb_matrix::FrameCanvas;
using rgb_matrix::RGBMatrix;

static volatile sig_atomic_t interrupt_received = 0;
static void InterruptHandler(int) { interrupt_received = 1; }

static int64_t MonotonicNs() {
  struct timespec ts;
  clock_gettime(CLOCK_MONOTONIC, &ts);
  return (int64_t)ts.tv_sec * 1000000000 + ts.tv_nsec;
}

// Reads exactly `size` bytes; false if the connection closed or a signal arrived first.
static bool ReadFully(int fd, uint8_t *buf, size_t size) {
  while (size > 0) {
    const ssize_t n = read(fd, buf, size);
    if (n <= 0) return false;
    buf += n;
    size -= n;
  }
  return true;
}

int main(int argc, char *argv[]) {
  RGBMatrix::Options defaults;
  RGBMatrix *matrix = RGBMatrix::CreateFromFlags(&argc, &argv, &defaults);
  if (matrix == NULL) return 1;
  if (argc != 2) {
    fprintf(stderr, "usage: %s PORT [--led-* options]\n", argv[0]);
    return 1;
  }
  const int port = atoi(argv[1]);

  // No SA_RESTART: a signal interrupts the blocking accept()/read() so we can exit.
  struct sigaction sa = {};
  sa.sa_handler = InterruptHandler;
  sigaction(SIGTERM, &sa, NULL);
  sigaction(SIGINT, &sa, NULL);

  const int server = socket(AF_INET, SOCK_STREAM, 0);
  const int one = 1;
  setsockopt(server, SOL_SOCKET, SO_REUSEADDR, &one, sizeof(one));
  struct sockaddr_in addr = {};
  addr.sin_family = AF_INET;
  addr.sin_addr.s_addr = htonl(INADDR_ANY);
  addr.sin_port = htons(port);
  if (bind(server, (struct sockaddr *)&addr, sizeof(addr)) != 0 || listen(server, 1) != 0) {
    perror("bind/listen");
    return 1;
  }

  const size_t frame_size = (size_t)matrix->width() * matrix->height() * sizeof(Color);
  std::vector<uint8_t> frame(frame_size);
  FrameCanvas *offscreen = matrix->CreateFrameCanvas();

  while (!interrupt_received) {
    const int conn = accept(server, NULL, NULL);
    if (conn < 0) {
      if (errno != EINTR) perror("accept");
      continue;
    }
    // The replies are tiny; send each one immediately.
    setsockopt(conn, IPPROTO_TCP, TCP_NODELAY, &one, sizeof(one));
    fprintf(stderr, "client connected\n");

    while (ReadFully(conn, frame.data(), frame_size)) {
      offscreen->SetPixels(0, 0, matrix->width(), matrix->height(), (Color *)frame.data());
      // Blocks until the refresh in progress ends; the next refresh shows the new frame.
      offscreen = matrix->SwapOnVSync(offscreen);
      const int64_t shown_ns = MonotonicNs();
      // MSG_NOSIGNAL: a client that has gone away must not kill the server with SIGPIPE.
      if (send(conn, &shown_ns, sizeof(shown_ns), MSG_NOSIGNAL) != sizeof(shown_ns)) break;
    }
    close(conn);
    fprintf(stderr, "client disconnected\n");
  }

  close(server);
  matrix->Clear();
  delete matrix;
  return 0;
}
