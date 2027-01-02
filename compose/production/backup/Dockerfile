# The "backup" service of docker-compose.prod.yml: scheduled backups to a bucket of MinIO or another S3 storage.
# Its own PostgreSQL image, not POSTGRES_IMAGE: that one may be Debian. The major version must be that of the server.
ARG BACKUP_BASE_IMAGE=postgres:18.7-alpine
FROM ${BACKUP_BASE_IMAGE}

# Extra CA certificates as in the Django image (every ssl_certificates/*.crt). First into the bundle as it is, because
# apk may need one of them already, behind a company proxy.
RUN --mount=type=bind,source=.,target=/ctx \
    mkdir -p /usr/local/share/ca-certificates \
    && for f in /ctx/ssl_certificates/*.crt; do \
        [ -f "$f" ] || continue; \
        cp "$f" /usr/local/share/ca-certificates/ && { echo; cat "$f"; } >> /etc/ssl/certs/ca-certificates.crt || exit 1; \
    done

# GNU tar, sha256sum and flock: the BusyBox ones lack options that backup.sh uses.
RUN apk add --no-cache ca-certificates coreutils flock rclone tar tzdata \
    && update-ca-certificates

# The same folders as in the repository: the script finds scripts/deploy/backup.sh from its own place.
COPY compose/production/backup/s3-backup.sh /app/compose/production/backup/
COPY scripts/deploy/backup.sh /app/scripts/deploy/
# The container runs as the owner of the uploads, whose number is not known here: everything must be readable for every
# user, whatever the modes in the checkout, and a new staging volume gets the modes of this folder.
RUN sed -i 's/\r$//' /app/compose/production/backup/s3-backup.sh /app/scripts/deploy/backup.sh \
    && chmod -R a+rX /app && chmod 755 /app/compose/production/backup/s3-backup.sh \
    && ln -s /app/compose/production/backup/s3-backup.sh /usr/local/bin/s3-backup \
    && mkdir -m 1777 /staging

ENTRYPOINT ["s3-backup"]
CMD ["schedule"]
