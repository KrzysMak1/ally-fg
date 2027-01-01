/* Ryzen AI 1.9 BF16 VAIML options. Never consume a user-supplied pass list. */
#ifndef ALLY_RIFE_VAIML_H
#define ALLY_RIFE_VAIML_H
#include <fcntl.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>

static int rife_level(const char *arg) {
    for (int i=1;i<=3;i++) {
        char option[32];
        snprintf(option,sizeof(option),"--vaiml-level=%d",i);
        if (!strcmp(arg,option)) return i;
    }
    return -1;
}

static int rife_config(const char *root,int level,char *path,size_t capacity) {
    if (level<1 || level>3) return 0;
    int len=snprintf(path,capacity,"%s/rife_vaiml.json",root);
    if (len<0 || (size_t)len>=capacity) return 0;
    int fd=open(path,O_WRONLY|O_CREAT|O_EXCL|O_CLOEXEC|O_NOFOLLOW,0600);
    if (fd<0) return 0;
    int n=dprintf(fd,
        "{\"passes\":[{\"name\":\"init\",\"plugin\":\"vaip-pass_init\"},"
        "{\"name\":\"vaiml_partition\",\"plugin\":\"vaip-pass_vaiml_partition\","
        "\"vaiml_config\":{\"optimize_level\":%d,\"preferred_data_storage\":\"auto\"}}],"
        "\"target\":\"VAIML\",\"targets\":[{\"name\":\"VAIML\","
        "\"pass\":[\"init\",\"vaiml_partition\"]}]}\n",level);
    return close(fd)==0 && n>0;
}
#endif
