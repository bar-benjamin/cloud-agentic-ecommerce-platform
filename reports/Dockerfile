FROM apache/spark:4.3.0-python3 AS local
USER root
RUN useradd --system --uid 10001 app && install -d -o app /data
COPY reports/*.py /reports/
USER 10001
ENTRYPOINT ["/opt/spark/bin/spark-submit", "--conf", "spark.log.level=WARN", "--conf", "spark.ui.enabled=false"]

# Reading from Amazon S3 needs three more libraries. One of them is large.
FROM local AS aws
ARG MAVEN=https://repo1.maven.org/maven2
USER root
ADD --chmod=644 $MAVEN/org/apache/hadoop/hadoop-aws/3.5.0/hadoop-aws-3.5.0.jar /opt/spark/jars/
ADD --chmod=644 $MAVEN/software/amazon/awssdk/bundle/2.35.4/bundle-2.35.4.jar /opt/spark/jars/
ADD --chmod=644 $MAVEN/software/amazon/s3/analyticsaccelerator/analyticsaccelerator-s3/1.3.1/analyticsaccelerator-s3-1.3.1.jar /opt/spark/jars/
USER 10001
