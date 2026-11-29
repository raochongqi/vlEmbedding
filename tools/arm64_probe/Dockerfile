# 老 ARM 预检镜像
#
# 从**仓库根目录**构建（要能 COPY 到 tools/arm64_probe/ 与模型上下文）：
#
#   docker build -f tools/arm64_probe/Dockerfile \
#     --build-context gemma=models/gemmaEmbedding \
#     -t vlarm64-probe .
#
# 然后在**模拟的**老 ARM 上跑（QEMU_CPU 是关键，见 README）：
#
#   docker run --rm --platform linux/arm64 -e QEMU_CPU=cortex-a53 \
#     vlarm64-probe python /probe2.py
FROM python:3.12-slim-bookworm

ENV PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple
ENV PIP_TRUSTED_HOST=pypi.tuna.tsinghua.edu.cn

# 与主镜像钉同一个版本，避免测的是另一个 onnxruntime
RUN pip install --no-cache-dir onnxruntime==1.24.4 numpy

# 模型用命名构建上下文传进来：bind mount 在 Windows/Docker Desktop 上会静默变空目录
# （共享缓存看不见新建目录），而 COPY 走 CLI，可靠。
COPY --from=gemma / /model/

COPY tools/arm64_probe/probe.py /probe.py
COPY tools/arm64_probe/probe2.py /probe2.py

CMD ["python", "/probe.py"]
