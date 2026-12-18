# Wisecow web app - container image
#
# The app is a 20-line bash script that needs three command line tools:
#   cowsay  -> draws the cow
#   fortune -> picks a random quote
#   nc      -> the "web server" (netcat listens on a port and prints an HTTP response)
#
# We use debian:bookworm-slim because those tools are packaged for Debian and
# the slim image keeps the download small (~80 MB vs ~900 MB for a full ubuntu image).

FROM debian:bookworm-slim

# Install only what the app needs, then delete the apt cache in the same layer
# so it does not end up in the final image.
# (DL3008 asks for pinned apt versions. Pinning "cowsay=3.03+dfsg2-8" style
# versions breaks the build as soon as Debian removes that exact version, which
# is why we deliberately do not pin here. The ignore line must sit directly
# above the RUN for hadolint to see it.)
# hadolint ignore=DL3008
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        cowsay \
        fortune-mod \
        netcat-openbsd \
    && rm -rf /var/lib/apt/lists/*

# IMPORTANT: Debian installs cowsay and fortune into /usr/games, which is NOT on
# the default PATH inside a container. Without this line wisecow.sh exits with
# "Install prerequisites." even though the tools are installed.
ENV PATH="/usr/games:${PATH}"

# Run as a normal user, not root. 10001 is an arbitrary unused uid.
RUN useradd --create-home --uid 10001 appuser

WORKDIR /app
COPY wisecow.sh /app/wisecow.sh

# The script writes a FIFO file called "response" into the working directory,
# so the app user must own /app.
RUN chmod +x /app/wisecow.sh && chown -R appuser:appuser /app

# Use the numeric uid rather than the name: it is unambiguous, and it matches
# the runAsUser value in k8s/10-deployment.yaml.
USER 10001

# The port the script listens on (hard-coded in wisecow.sh).
EXPOSE 4499

CMD ["./wisecow.sh"]
