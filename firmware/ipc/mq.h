/*
 * mq.h —— 基于消息队列的 IPC 通道
 * 阶段 0 元内核层：固定容量环形消息队列，消息可携带能力令牌句柄。
 *
 * 消息格式（对应项目书：固定头部 + 数据负载）：
 *   头部 = 消息类型、长度、发送者能力句柄；负载 = 定长字节数组。
 *
 * 阶段 0 裁剪说明：
 * - 队列满/空时发送/接收直接返回失败（非阻塞）；阻塞等待与同步/异步语义待后续强化。
 * - 消息携带能力句柄；完整的「消息内嵌能力副本、跨任务自动授权」待能力与调度联动后实现。
 */
#ifndef DAOMETA_MQ_H
#define DAOMETA_MQ_H

#include <stddef.h>
#include <stdbool.h>
#include <stdint.h>

#define MQ_PAYLOAD_LEN   32U
#define MQ_INVALID       (-1)

typedef struct {
    uint32_t type;                  /* 消息类型 */
    uint32_t length;                /* 负载有效字节数 */
    int      sender_cap;            /* 发送者能力令牌句柄，无则 MQ_INVALID */
    uint8_t  payload[MQ_PAYLOAD_LEN];
} mq_msg_t;

void     mq_init(void);

int      mq_create(void);                       /* 创建队列，返回句柄 */
bool     mq_destroy(int mq);                    /* 关闭通道并回收槽位 */
bool     mq_send(int mq, const mq_msg_t *msg);  /* 入队；满则失败 */
bool     mq_recv(int mq, mq_msg_t *out);        /* 出队；空则失败 */
size_t   mq_pending(int mq);                    /* 队列中待取消息数 */
bool     mq_is_clean(void);                     /* 全部队列已回收 */

#endif /* DAOMETA_MQ_H */
