/*
 * mq.c —— 环形消息队列实现（非阻塞）
 */
#include "mq.h"

#define MQ_TABLE_SIZE   4U
#define MQ_DEPTH        4U

typedef struct {
    bool      used;
    mq_msg_t  buf[MQ_DEPTH];
    size_t    head;
    size_t    tail;
    size_t    count;
} mq_slot_t;

static mq_slot_t s_mqs[MQ_TABLE_SIZE];
static size_t    s_open;

static bool lookup(int mq, mq_slot_t **out)
{
    if (mq < 0 || (size_t)mq >= MQ_TABLE_SIZE) {
        return false;
    }
    if (!s_mqs[(size_t)mq].used) {
        return false;
    }
    *out = &s_mqs[mq];
    return true;
}

void mq_init(void)
{
    for (size_t i = 0; i < MQ_TABLE_SIZE; i++) {
        s_mqs[i].used = false;
        s_mqs[i].head = 0U;
        s_mqs[i].tail = 0U;
        s_mqs[i].count = 0U;
    }
    s_open = 0U;
}

int mq_create(void)
{
    for (size_t i = 0; i < MQ_TABLE_SIZE; i++) {
        if (!s_mqs[i].used) {
            s_mqs[i].used = true;
            s_mqs[i].head = 0U;
            s_mqs[i].tail = 0U;
            s_mqs[i].count = 0U;
            s_open++;
            return (int)i;
        }
    }
    return MQ_INVALID;
}

bool mq_destroy(int mq)
{
    mq_slot_t *q;
    if (!lookup(mq, &q)) {
        return false;                     /* 幂等 */
    }
    q->used = false;
    q->head = q->tail = q->count = 0U;
    s_open--;
    return true;
}

bool mq_send(int mq, const mq_msg_t *msg)
{
    mq_slot_t *q;
    if (msg == NULL || !lookup(mq, &q)) {
        return false;
    }
    if (q->count >= MQ_DEPTH) {
        return false;                     /* 队列满 */
    }
    q->buf[q->tail] = *msg;
    q->tail = (q->tail + 1U) % MQ_DEPTH;
    q->count++;
    return true;
}

bool mq_recv(int mq, mq_msg_t *out)
{
    mq_slot_t *q;
    if (out == NULL || !lookup(mq, &q)) {
        return false;
    }
    if (q->count == 0U) {
        return false;                     /* 队列空 */
    }
    *out = q->buf[q->head];
    q->head = (q->head + 1U) % MQ_DEPTH;
    q->count--;
    return true;
}

size_t mq_pending(int mq)
{
    mq_slot_t *q;
    if (!lookup(mq, &q)) {
        return 0U;
    }
    return q->count;
}

bool mq_is_clean(void)
{
    return s_open == 0U;
}
