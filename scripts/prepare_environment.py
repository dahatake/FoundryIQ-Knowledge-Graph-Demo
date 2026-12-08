"""azd provision 前に、デモ画面へのアクセスを許可する CIDR を設定する。"""
import ipaddress
import os
import subprocess
import urllib.request


def main():
    cidr = os.environ.get("DEMO_ALLOWED_CIDR", "").strip()
    if not cidr:
        with urllib.request.urlopen("https://api.ipify.org", timeout=30) as response:
            address = ipaddress.ip_address(response.read().decode().strip())
        cidr = f"{address}/{address.max_prefixlen}"
    networks = [ipaddress.ip_network(value.strip(), strict=False) for value in cidr.split(",")]
    if any(network.prefixlen == 0 for network in networks):
        raise ValueError("全インターネットへの公開は許可しません。デモ実施元の CIDR を指定してください。")
    subprocess.run(["azd", "env", "set", "DEMO_ALLOWED_CIDR", ",".join(map(str, networks))],
                   shell=os.name == "nt", check=True)
    print("Container Apps ingress: access restricted to the configured demo network.")


if __name__ == "__main__":
    main()
