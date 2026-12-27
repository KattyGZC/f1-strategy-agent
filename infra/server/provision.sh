#!/usr/bin/env sh
# Makes an Ubuntu 24.04 host the server of ADR 0026, and keeps it so: every step checks before it
# changes, so a second run changes nothing. It creates the admin and the deploy users with the
# keys it is given, then turns off root login and password SSH; installs Docker Engine with the
# compose plugin; applies security upgrades by itself and reboots for them at night; adds a swap
# file and a host firewall. The provider's network firewall is set in its panel (docs/server.md).
#
# Usage: sh provision.sh ADMIN_KEY_FILE DEPLOY_KEY_FILE, as root
#   ADMIN_KEY_FILE   the public SSH key of the person who runs the host; it logs in as ops, with sudo
#   DEPLOY_KEY_FILE  the public SSH key the deploy logs in with, as deploy, in the docker group
set -eu

admin_key_file="$1"
deploy_key_file="$2"
admin_user=ops
deploy_user=deploy
app_dir=/srv/f1
swap_file=/swapfile
swap_size=2G
# mongod 8 refuses kernels 6.19 to 7.0.13 (SERVER-121912); 24.04's GA kernel is 6.8 and its
# security updates stay on 6.8, while the HWE track moves to the kernels it refuses.
kernel_series=6.8
reboot_time_utc=04:00

# shellcheck source=/dev/null # the host's own file, read for ID, VERSION_ID and VERSION_CODENAME
. /etc/os-release

log() {
  echo "provision: $*"
}

fail() {
  echo "provision: $*" >&2
  exit 1
}

# Writes stdin to a file when its content differs; prints "changed" when it wrote.
put_file() {
  path="$1"
  mode="$2"
  new="$(mktemp)"
  cat > "$new"
  if [ -f "$path" ] && cmp --silent "$new" "$path"; then
    rm "$new"
    return 0
  fi
  install -D --mode "$mode" "$new" "$path"
  rm "$new"
  echo changed
}

check_host() {
  [ "$(id -u)" = 0 ] || fail "run as root (sudo)"
  [ -s "$admin_key_file" ] || fail "no admin key at $admin_key_file"
  [ -s "$deploy_key_file" ] || fail "no deploy key at $deploy_key_file"
  [ "$ID $VERSION_ID" = "ubuntu 24.04" ] || fail "this host runs $PRETTY_NAME, not Ubuntu 24.04"
  case "$(uname -r)" in
    "$kernel_series".*) ;;
    *) fail "the running kernel is $(uname -r), not the $kernel_series GA kernel mongod 8 accepts" ;;
  esac
  hwe="$(dpkg-query --show --showformat '${Package} ${Status}\n' 'linux-*-hwe-24.04' 2> /dev/null | grep ' installed$' || true)"
  [ -z "$hwe" ] || fail "the HWE kernel track is installed ($hwe); it moves to kernels mongod 8 refuses"
}

install_packages() {
  export DEBIAN_FRONTEND=noninteractive
  apt-get update --quiet
  apt-get install --yes --quiet --no-upgrade ca-certificates curl ufw unattended-upgrades
}

# Docker's own repository: Ubuntu's docker.io lags behind the compose features the stack uses.
install_docker() {
  if [ ! -s /etc/apt/keyrings/docker.asc ]; then
    key="$(mktemp)"
    curl --fail --silent --show-error --location --output "$key" https://download.docker.com/linux/ubuntu/gpg
    install -D --mode 0644 "$key" /etc/apt/keyrings/docker.asc
    rm "$key"
  fi
  repository_changed="$(echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu $VERSION_CODENAME stable" \
    | put_file /etc/apt/sources.list.d/docker.list 0644)"
  if [ -n "$repository_changed" ]; then
    apt-get update --quiet
  fi
  # Installed once; the unattended upgrades keep it patched.
  apt-get install --yes --quiet --no-upgrade docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
  # The default json-file driver never rotates; local rotates and keeps logs readable by Alloy.
  # live-restore keeps the containers running while an upgrade restarts the daemon.
  daemon_changed="$(echo '{ "log-driver": "local", "live-restore": true }' | put_file /etc/docker/daemon.json 0644)"
  if [ -n "$daemon_changed" ]; then
    systemctl restart docker
  fi
  systemctl enable --now docker
}

# usermod rewrites the group files even for a member, so it runs only for one who is not.
join_group() {
  if ! id --name --groups "$1" | tr ' ' '\n' | grep --quiet --line-regexp "$2"; then
    usermod --append --groups "$2" "$1"
  fi
}

# A user without a password, who logs in with the one key given.
add_user() {
  user="$1"
  key_file="$2"
  if ! id "$user" > /dev/null 2>&1; then
    useradd --create-home --shell /bin/bash "$user"
  fi
  put_file "/home/$user/.ssh/authorized_keys" 0600 < "$key_file" > /dev/null
  chown --recursive "$user:$user" "/home/$user/.ssh"
  chmod 0700 "/home/$user/.ssh"
}

# The admin has sudo without a password, since it has none; root's login closes after this.
create_admin_user() {
  add_user "$admin_user" "$admin_key_file"
  join_group "$admin_user" sudo
  sudoers="$(mktemp)"
  echo "$admin_user ALL=(ALL) NOPASSWD: ALL" > "$sudoers"
  visudo --check --quiet --file "$sudoers" || fail "visudo rejects the admin's sudoers line"
  put_file "/etc/sudoers.d/90-$admin_user" 0440 < "$sudoers" > /dev/null
  rm "$sudoers"
}

create_deploy_user() {
  add_user "$deploy_user" "$deploy_key_file"
  join_group "$deploy_user" docker
  install --directory --owner "$deploy_user" --group "$deploy_user" --mode 0750 "$app_dir"
  # The deploy installs the refresh's timer as a user unit (ADR 0028), which runs only while the
  # user's manager does; lingering keeps it running with nobody logged in.
  if [ ! -f "/var/lib/systemd/linger/$deploy_user" ]; then
    loginctl enable-linger "$deploy_user"
  fi
}

# A drop-in read before the image's own: sshd keeps the first value it reads for each option.
harden_ssh() {
  changed="$(put_file /etc/ssh/sshd_config.d/00-f1.conf 0644 << 'EOF'
PermitRootLogin no
PasswordAuthentication no
KbdInteractiveAuthentication no
EOF
)"
  sshd -t || fail "sshd rejects its configuration"
  if [ -n "$changed" ]; then
    systemctl try-reload-or-restart ssh.service
  fi
}

enable_upgrades() {
  put_file /etc/apt/apt.conf.d/20auto-upgrades 0644 << 'EOF' > /dev/null
APT::Periodic::Update-Package-Lists "1";
APT::Periodic::Unattended-Upgrade "1";
EOF
  # Docker's repository besides Ubuntu's security pocket. A kernel or libc fix applies only after a
  # reboot; every service has restart: unless-stopped.
  put_file /etc/apt/apt.conf.d/52f1-unattended-upgrades 0644 << EOF > /dev/null
Unattended-Upgrade::Origins-Pattern { "origin=Docker,label=Docker CE,archive=\${distro_codename}"; };
Unattended-Upgrade::Automatic-Reboot "true";
Unattended-Upgrade::Automatic-Reboot-Time "$reboot_time_utc";
EOF
  if [ "$(timedatectl show --property Timezone --value)" != UTC ]; then
    timedatectl set-timezone UTC
  fi
}

add_swap() {
  if [ ! -f "$swap_file" ]; then
    fallocate --length "$swap_size" "$swap_file"
    chmod 0600 "$swap_file"
    mkswap "$swap_file" > /dev/null
  fi
  if ! swapon --show=NAME --noheadings | grep --quiet --line-regexp "$swap_file"; then
    swapon "$swap_file"
  fi
  grep --quiet "^$swap_file " /etc/fstab || echo "$swap_file none swap sw 0 0" >> /etc/fstab
  # Swap is a cushion, not working memory; Redis forks to rewrite its log and asks for overcommit.
  sysctl_changed="$(put_file /etc/sysctl.d/90-f1.conf 0644 << 'EOF'
vm.swappiness = 10
vm.overcommit_memory = 1
EOF
)"
  if [ -n "$sysctl_changed" ]; then
    sysctl --quiet --load /etc/sysctl.d/90-f1.conf
  fi
}

# The host's own services, on IPv4 and IPv6; ports Docker publishes bypass it, and only Caddy's are.
# ufw rewrites its files on every default or enable, so each runs only when the state differs.
enable_firewall() {
  status="$(ufw status verbose)"
  case "$status" in
    *"Default: deny (incoming), allow (outgoing)"*) ;;
    *)
      ufw default deny incoming > /dev/null
      ufw default allow outgoing > /dev/null
      ;;
  esac
  for port in 22 80 443; do
    case "$status" in
      *"$port/tcp "*"ALLOW IN"*"$port/tcp (v6) "*"ALLOW IN"*) ;;
      *) ufw allow "$port/tcp" > /dev/null ;;
    esac
  done
  case "$status" in
    "Status: active"*) ;;
    *) ufw --force enable > /dev/null ;;
  esac
}

check_host
install_packages
install_docker
create_admin_user
create_deploy_user
harden_ssh
enable_upgrades
add_swap
enable_firewall
log "the host is provisioned: $(docker --version), $(docker compose version)"
