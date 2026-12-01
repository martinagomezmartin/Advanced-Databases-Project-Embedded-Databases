/*
 * tpcc_load.c
 *
 * Portable CSV data generator based on TPC-C v5.11 Appendix A.6
 * ("Sample Load Program") and Clause 4.3 (Initial Database Population).
 *
 * This is a standalone adaptation: Appendix A.6 uses embedded SQL and
 * database-specific helper routines. This version writes CSV files so the
 * same generated data can be loaded into SQLite and DuckDB.
 *
 * Usage:
 *   ./tpcc_load [warehouses] [seed] [output_directory]
 *
 * Defaults: 1 warehouse, seed 12345, output directory "tpcc_data".
 *
 * NOTE: This is a teaching/data-loading utility, not a certified TPC-C
 * implementation. Review it against the complete v5.11 specification before
 * describing results as TPC-C compliant.
 */
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <string.h>
#include <time.h>
#include <sys/stat.h>
#include <errno.h>

#define ITEMS 100000
#define DISTRICTS 10
#define CUSTOMERS 3000
#define ORDERS 3000

static uint64_t rng_state = 1;

static uint32_t rnd32(void) {
    /* xorshift64* deterministic PRNG */
    uint64_t x = rng_state;
    x ^= x >> 12; x ^= x << 25; x ^= x >> 27;
    rng_state = x;
    return (uint32_t)((x * UINT64_C(2685821657736338717)) >> 32);
}
static int rnd(int lo, int hi) {
    return lo + (int)(rnd32() % (uint32_t)(hi - lo + 1));
}
static void alpha(char *out, int minlen, int maxlen) {
    static const char chars[] = "ABCDEFGHIJKLMNOPQRSTUVWXYZ";
    int n = rnd(minlen, maxlen);
    for (int i = 0; i < n; ++i) out[i] = chars[rnd(0, 25)];
    out[n] = '\0';
}
static void digits(char *out, int n) {
    for (int i = 0; i < n; ++i) out[i] = (char)('0' + rnd(0, 9));
    out[n] = '\0';
}
static void address(char *s1, char *s2, char *city, char *state, char *zip) {
    alpha(s1, 10, 20); alpha(s2, 10, 20); alpha(city, 10, 20);
    alpha(state, 2, 2); digits(zip, 9);
}
static void lastname(int n, char *out) {
    static const char *syll[] = {
        "BAR","OUGHT","ABLE","PRI","PRES","ESE","ANTI","CALLY","ATION","EING"
    };
    snprintf(out, 16, "%s%s%s", syll[n/100], syll[(n/10)%10], syll[n%10]);
}
static int nurand(int a, int x, int y) {
    /* TPC-C NURand form; A is 255 for customer IDs and  s_last names. */
    int c = rnd(0, a);
    return (((rnd(x, y) | rnd(0, a)) + c) % (y - x + 1)) + x;
}
static void csvstr(FILE *f, const char *s) {
    fputc('"', f);
    for (; *s; ++s) {
        if (*s == '"') fputc('"', f);
        fputc(*s, f);
    }
    fputc('"', f);
}
static FILE *open_csv(const char *dir, const char *name) {
    char path[1024];
    snprintf(path, sizeof(path), "%s/%s.csv", dir, name);
    FILE *f = fopen(path, "w");
    if (!f) { fprintf(stderr, "Cannot open %s: %s\n", path, strerror(errno)); exit(1); }
    return f;
}
static void close_csv(FILE *f) {
    if (fclose(f) != 0) { perror("fclose"); exit(1); }
}
static void timestamp(char out[20]) {
    time_t now = time(NULL);
    struct tm *t = gmtime(&now);
    strftime(out, 20, "%Y-%m-%d %H:%M:%S", t);
}
static void originalize(char *s) {
    size_t n = strlen(s);
    if (n >= 8) {
        int p = rnd(0, (int)n - 8);
        memcpy(s + p, "ORIGINAL", 8);
    }
}
static void mark_ten_percent(unsigned char *flags, int n) {
    memset(flags, 0, (size_t)n);
    int marked = n / 10;
    for (int i = 0; i < marked; ++i) {
        int p;
        do { p = rnd(0, n - 1); } while (flags[p]);
        flags[p] = 1;
    }
}
static void make_permutation(int *a, int n) {
    for (int i = 0; i < n; ++i) a[i] = i + 1;
    for (int i = n - 1; i > 0; --i) {
        int j = rnd(0, i), t = a[i]; a[i] = a[j]; a[j] = t;
    }
}
static void make_data(const char *dir, int warehouses) {
    char ts[20]; timestamp(ts);
    FILE *item = open_csv(dir, "item");
    FILE *wh = open_csv(dir, "warehouse");
    FILE *stock = open_csv(dir, "stock");
    FILE *dist = open_csv(dir, "district");
    FILE *cust = open_csv(dir, "customer");
    FILE *hist = open_csv(dir, "history");
    FILE *orders = open_csv(dir, "orders");
    FILE *ol = open_csv(dir, "order_line");
    FILE *no = open_csv(dir, "new_order");

    fprintf(item, "i_id,i_name,i_price,i_data\n");
    fprintf(wh, "w_id,w_name,w_street_1,w_street_2,w_city,w_state,w_zip,w_tax,w_ytd\n");
    fprintf(stock, "s_i_id,s_w_id,s_quantity,s_dist_01,s_dist_02,s_dist_03,s_dist_04,s_dist_05,s_dist_06,s_dist_07,s_dist_08,s_dist_09,s_dist_10,s_data,s_ytd,s_cnt_order,s_cnt_remote\n");
    fprintf(dist, "d_id,d_w_id,d_name,d_street_1,d_street_2,d_city,d_state,d_zip,d_tax,d_ytd,d_next_o_id\n");
    fprintf(cust, "c_id,c_d_id,c_w_id,c_first,c_middle,c_last,c_street_1,c_street_2,c_city,c_state,c_zip,c_phone,c_since,c_credit,c_credit_lim,c_discount,c_balance,c_data,c_ytd_payment,c_cnt_payment,c_cnt_delivery\n");
    fprintf(hist, "h_c_id,h_c_d_id,h_c_w_id,h_w_id,h_d_id,h_date,h_amount,h_data\n");
    fprintf(orders, "o_id,o_c_id,o_d_id,o_w_id,o_entry_d,o_carrier_id,o_ol_cnt,o_all_local\n");
    fprintf(ol, "ol_o_id,ol_d_id,ol_w_id,ol_number,ol_i_id,ol_supply_w_id,ol_quantity,ol_amount,ol_dist_info,ol_delivery_d\n");
    fprintf(no, "no_o_id,no_d_id,no_w_id\n");

    /* ITEM: 100,000 rows globally; exactly 10% contain ORIGINAL. */
    unsigned char *flags = calloc(ITEMS, 1);
    if (!flags) { perror("calloc"); exit(1); }
    mark_ten_percent(flags, ITEMS);
    for (int id = 1; id <= ITEMS; ++id) {
        char name[32], data[64]; alpha(name, 14, 24); alpha(data, 26, 50);
        if (flags[id-1]) originalize(data);
        fprintf(item, "%d,", id); csvstr(item, name);
        fprintf(item, ",%.2f,", rnd(100, 10000) / 100.0); csvstr(item, data); fputc('\n', item);
    }
    free(flags);

    int *perm = malloc(CUSTOMERS * sizeof(int));
    if (!perm) { perror("malloc"); exit(1); }

    for (int w = 1; w <= warehouses; ++w) {
        char name[32], s1[32], s2[32], city[32], state[8], zip[16];
        alpha(name, 6, 10); address(s1,s2,city,state,zip);
        fprintf(wh, "%d,", w); csvstr(wh,name); fputc(',',wh);
        csvstr(wh,s1); fputc(',',wh); csvstr(wh,s2); fputc(',',wh);
        csvstr(wh,city); fputc(',',wh); csvstr(wh,state); fputc(',',wh);
        csvstr(wh,zip); fprintf(wh,",%.2f,3000000.00\n", rnd(10,20)/100.0);

        /* STOCK: 100,000 rows per warehouse; 10% ORIGINAL. */
        flags = calloc(ITEMS, 1);
        if (!flags) { perror("calloc"); exit(1); }
        mark_ten_percent(flags, ITEMS);
        for (int iid = 1; iid <= ITEMS; ++iid) {
            char d[10][32], data[64];
            for (int k=0;k<10;++k) alpha(d[k],24,24);
            alpha(data,26,50); if (flags[iid-1]) originalize(data);
            fprintf(stock,"%d,%d,%d",iid,w,rnd(10,100));
            for (int k=0;k<10;++k) { fputc(',',stock); csvstr(stock,d[k]); }
            fputc(',',stock); csvstr(stock,data);
            fprintf(stock,",0,0,0\n");
        }
        free(flags);

        /* DISTRICT and its 3,000 customers per district. */
        for (int d=1; d<=DISTRICTS; ++d) {
            char dn[32]; address(s1,s2,city,state,zip); alpha(dn,6,10);
            fprintf(dist,"%d,%d,",d,w); csvstr(dist,dn); fputc(',',dist);
            csvstr(dist,s1); fputc(',',dist); csvstr(dist,s2); fputc(',',dist);
            csvstr(dist,city); fputc(',',dist); csvstr(dist,state); fputc(',',dist);
            csvstr(dist,zip); fprintf(dist,",%.2f,30000.00,3001\n",rnd(10,20)/100.0);

            for (int c=1;c<=CUSTOMERS;++c) {
                char first[24], last[16], cs1[32],cs2[32],ccity[32],cstate[8],czip[16];
                char phone[20], credit[3], cdata[520], hdata[32];
                alpha(first,8,16); strcpy(credit, (rnd(1,10)==1) ? "BC" : "GC");
                if (c<=1000) lastname(c-1,last); else lastname(nurand(255,0,999),last);
                address(cs1,cs2,ccity,cstate,czip); digits(phone,16); alpha(cdata,300,500);
                fprintf(cust,"%d,%d,%d,",c,d,w); csvstr(cust,first);
                fputs(",\"OE\",",cust); csvstr(cust,last); fputc(',',cust);
                csvstr(cust,cs1); fputc(',',cust); csvstr(cust,cs2); fputc(',',cust);
                csvstr(cust,ccity); fputc(',',cust); csvstr(cust,cstate); fputc(',',cust);
                csvstr(cust,czip); fputc(',',cust); csvstr(cust,phone); fputc(',',cust);
                csvstr(cust,ts); fputc(',',cust); csvstr(cust,credit);
                fprintf(cust,",50000,%.4f,-10.00,",rnd(0,5000)/10000.0);
                csvstr(cust,cdata); fputs(",10.00,1,0\n",cust);

                alpha(hdata,12,24);
                fprintf(hist,"%d,%d,%d,%d,%d,",c,d,w,w,d); csvstr(hist,ts);
                fputs(",10.00,",hist); csvstr(hist,hdata); fputc('\n',hist);
            }

            /* 3,000 orders per district, customer permutation, 5-15 lines.
               Orders 1..2100 delivered; 2101..3000 are NEW_ORDER. */
            make_permutation(perm,CUSTOMERS);
            for (int oid=1; oid<=ORDERS; ++oid) {
                int cid=perm[oid-1], nlines=rnd(5,15), carrier=rnd(1,10);
                fprintf(orders,"%d,%d,%d,%d,",oid,cid,d,w); csvstr(orders,ts);
                if (oid<=2100) fprintf(orders,",%d,%d,1\n",carrier,nlines);
                else fprintf(orders,",,%d,1\n",nlines);
                for (int line=1; line<=nlines; ++line) {
                    char info[32]; alpha(info,24,24);
                    int iid=rnd(1,ITEMS);
                    double amount=(oid<=2100)?0.0:rnd(1,999999)/100.0;
                    fprintf(ol,"%d,%d,%d,%d,%d,%d,5,%.2f,",oid,d,w,line,iid,w,amount);
                    csvstr(ol,info); fputc(',',ol);
                    if (oid<=2100) csvstr(ol,ts);
                    fputc('\n',ol);
                }
                if (oid>2100) fprintf(no,"%d,%d,%d\n",oid,d,w);
            }
        }
        fprintf(stderr,"Generated warehouse %d of %d\n",w,warehouses);
    }
    free(perm);
    close_csv(item); close_csv(wh); close_csv(stock); close_csv(dist);
    close_csv(cust); close_csv(hist); close_csv(orders); close_csv(ol); close_csv(no);
}

int main(int argc, char **argv) {
    int warehouses = 1;
    uint64_t seed = 12345;
    const char *dir = "tpcc_data";
    if (argc > 1) warehouses = atoi(argv[1]);
    if (argc > 2) seed = (uint64_t)strtoull(argv[2], NULL, 10);
    if (argc > 3) dir = argv[3];
    if (warehouses < 1) {
        fprintf(stderr,"Usage: %s [warehouses>=1] [seed] [output_directory]\n",argv[0]);
        return 2;
    }
    rng_state = seed ? seed : 1;
#ifdef _WIN32
    if (_mkdir(dir) != 0 && errno != EEXIST) { perror("mkdir"); return 1; }
#else
    if (mkdir(dir, 0775) != 0 && errno != EEXIST) { perror("mkdir"); return 1; }
#endif
    fprintf(stderr,"TPC-C CSV loader: warehouses=%d seed=%llu output=%s\n",
            warehouses,(unsigned long long)seed,dir);
    make_data(dir,warehouses);
    puts("Data generation completed.");
    return 0;
}
