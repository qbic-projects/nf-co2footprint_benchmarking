rm -rf results/$1
mkdir -p results/$1
for i in {1..3}; do
        docker run -it --privileged turbostress --cpu-info=False --load-step=10 --ipsec=false 2>&1  | sed -n '/^stress-ng/!{/^[a-zA-Z]/p}' > results/$1/ts-$2-"$i".csv
        sleep 10m
done