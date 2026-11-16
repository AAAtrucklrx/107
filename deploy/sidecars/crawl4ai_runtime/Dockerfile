ARG CRAWL4AI_BASE_IMAGE=unclecode/crawl4ai@sha256:636a6f9e5127f54771f14f709bf1b95693aacc30512426b26d09768b0269f1f4
FROM ${CRAWL4AI_BASE_IMAGE}
USER root
COPY requirements.txt /tmp/xiaowa-policy-requirements.txt
RUN pip install --no-cache-dir --no-deps --require-hashes -r /tmp/xiaowa-policy-requirements.txt
COPY __init__.py navigation.py robots.py peer.py /usr/local/lib/python3.12/site-packages/xiaowa_crawl_policy/
COPY patch_upstream.py /tmp/xiaowa-patch-upstream.py
RUN python /tmp/xiaowa-patch-upstream.py \
    && rm /tmp/xiaowa-patch-upstream.py /tmp/xiaowa-policy-requirements.txt \
    && chmod -R a-w /usr/local/lib/python3.12/site-packages/xiaowa_crawl_policy
USER appuser
