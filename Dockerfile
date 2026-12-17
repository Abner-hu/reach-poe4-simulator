# Build the .deb in a throw-away stage, then install it like on a real host.
FROM ubuntu:24.04 AS build
COPY . /src
RUN /src/packaging/build-deb.sh /out

FROM ubuntu:24.04
COPY --from=build /out/ /tmp/out/
RUN apt-get update \
    && apt-get install -y --no-install-recommends /tmp/out/reach-poe4-simulator_*_all.deb \
    && rm -rf /var/lib/apt/lists/* /tmp/out \
    && useradd --system --no-create-home --shell /usr/sbin/nologin poe4sim \
    && install -d -o poe4sim /var/lib/reach-poe4-simulator
USER poe4sim
EXPOSE 7001
VOLUME ["/var/lib/reach-poe4-simulator"]
HEALTHCHECK --interval=30s --timeout=3s CMD \
    python3 -c "import socket; socket.create_connection(('127.0.0.1', 7001), 2).close()"
ENTRYPOINT ["reach-poe4-simulator", "--state-file", "/var/lib/reach-poe4-simulator/state.json"]
CMD ["--bind", "0.0.0.0", "--port", "7001"]
