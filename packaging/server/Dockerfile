# Author: Vagan Sarukhanov
# Company: Magnetoring LLC (Armenia)
# Email: vagan@magnetoring.am
# Date: 21.12.2026
# build.py supplies an allowlisted context with the verified Linux wheels expanded.
FROM python:3.12-slim-bookworm@sha256:139b4d7d7a59d354cc889099e972f4b3e1652b71ee03209024e74c76660d8ac7
COPY rootfs/ /
WORKDIR /app
ENV PYTHONPATH=/app/vendor
USER 10001:10001
ENTRYPOINT ["python", "-B", "-u", "-m", "server"]
CMD ["--serve"]
