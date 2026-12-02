local_addrs = ["127.0.0.0/8", "::1"];
dns {
  nameserver = ["127.0.0.1"];
  timeout = 2s;
  retransmits = 3;
}
