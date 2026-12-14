#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>

int main(void) {
    void *d = malloc(64);
    uint64_t fh = (unsigned long) d;
    void *back = (void *) (uintptr_t) fh;
    printf("sizeof(void*)=%zu sizeof(unsigned long)=%zu sizeof(uintptr_t)=%zu\n",
           sizeof(void *), sizeof(unsigned long), sizeof(uintptr_t));
    printf("orig=%p fh=0x%016llx back=%p equal=%d\n",
           d, (unsigned long long) fh, back, d == back);
    free(d);
    return 0;
}
